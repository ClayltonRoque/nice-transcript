"""Tarefas executadas pelos workers RQ."""

from pathlib import Path

from app import create_app
from app.jobs.repository import (
    get_job,
    complete_transcript_job,
    clear_job_artifact_metadata,
    save_audio_artifact,
    save_audio_chunks,
    save_merged_transcript,
    save_chunk_transcription,
    set_job_status,
)
from pipeline.audio_extract import extract_audio
from pipeline.chunk_audio import chunk_audio
from pipeline.audio_padding import add_edge_silence
from models.whisper_asr import WhisperASR
from models.qwen3_asr import Qwen3ASR
from pipeline.merge_segments import merge_segments
from storage.cleanup import cleanup_job_directory
from pipeline.vocal_separation import separate_vocals
from pipeline.vad_trim import map_compact_time, trim_silence
from pipeline.music_vad import trim_music_vocals


def prepare_audio_job(job_id: str) -> dict:
    """Prepara e transcreve todos os chunks de um job, persistindo o progresso."""
    app = create_app()
    with app.app_context():
        job = get_job(job_id)
        if job is None:
            return {"status": "missing", "job_id": job_id}
        if job.audio_path and job.chunks:
            return {"status": "already_prepared", "job_id": job_id, "chunk_count": len(job.chunks)}
        if job.status != "queued":
            return {"status": job.status, "job_id": job_id}

        set_job_status(
            job,
            "queued",
            current_step="extracting_audio",
            progress=15,
        )
        try:
            sample_rate_mode = job.options.get("sample_rate_mode", "16khz")
            target_sample_rate = 16_000 if sample_rate_mode == "16khz" else None
            audio_filename = "audio-16khz-mono.wav" if target_sample_rate else "audio-original-rate-mono.wav"
            output_path = str(Path(job.media_path).parent / audio_filename)
            audio_info = extract_audio(
                job.media_path,
                output_path,
                job.audio_stream_index,
                target_sample_rate=target_sample_rate,
                timeout_seconds=max(60, app.config["RQ_JOB_TIMEOUT_SECONDS"] - 60),
            )
            save_audio_artifact(job, audio_info, job.audio_offset_seconds or 0.0)
            inference_audio_path = audio_info["path"]
            audio_source = "original"
            if job.options.get("mode") == "music" and job.options.get("separate_vocals"):
                try:
                    inference_audio_path = separate_vocals(
                        audio_info["path"], str(Path(job.media_path).parent),
                        model=app.config.get("DEMUCS_MODEL", "htdemucs"),
                        device=app.config.get("DEMUCS_DEVICE", "cpu"),
                        target_sample_rate=target_sample_rate,
                    )
                    audio_source = "vocal_stem"
                except Exception:
                    app.logger.exception("Demucs falhou no job %s; usando áudio original", job_id)
            use_vad = job.options.get("use_vad", True) and job.options.get("mode", "speech") != "music"
            if use_vad:
                set_job_status(
                    job,
                    "queued",
                    current_step="detecting_speech",
                    progress=27,
                )
                vad_result = trim_silence(
                    inference_audio_path,
                    str(Path(job.media_path).parent),
                    padding_seconds=app.config.get("SILERO_VAD_PADDING_SECONDS", 4.0),
                    threshold=app.config.get("SILERO_VAD_THRESHOLD", 0.5),
                    min_speech_duration_ms=app.config.get("SILERO_VAD_MIN_SPEECH_MS", 250),
                    min_silence_duration_ms=app.config.get("SILERO_VAD_MIN_SILENCE_MS", 500),
                )
                inference_audio_path = vad_result["path"]
                job.options = {
                    **job.options,
                    "vad_status": "trimmed" if vad_result["trimmed"] else "no_speech_fallback",
                    "vad_speech_regions": vad_result["speech_regions"],
                    "vad_time_map": vad_result["time_map"],
                }
                if not vad_result["trimmed"]:
                    app.logger.warning("Silero VAD não encontrou fala no job %s; usando áudio inteiro", job_id)
            elif job.options.get("mode") == "music" and audio_source == "vocal_stem":
                set_job_status(
                    job,
                    "queued",
                    current_step="detecting_vocals",
                    progress=27,
                )
                try:
                    vocal_result = trim_music_vocals(
                        audio_info["path"],
                        inference_audio_path,
                        str(Path(job.media_path).parent),
                        threshold=app.config.get("MUSIC_VAD_THRESHOLD", 0.5),
                        padding_seconds=app.config.get("MUSIC_VAD_PADDING_SECONDS", 1.0),
                        device=app.config.get("MUSIC_VAD_DEVICE", "cpu"),
                    )
                    inference_audio_path = vocal_result["path"]
                    job.options = {
                        **job.options,
                        "vad_status": "music_vocals_trimmed" if vocal_result["trimmed"] else "music_no_vocals_fallback",
                        "vad_speech_regions": vocal_result["speech_regions"],
                        "vad_time_map": vocal_result["time_map"],
                    }
                    if not vocal_result["trimmed"]:
                        app.logger.warning(
                            "Detector não encontrou atividade vocal no job %s; usando stem inteiro", job_id
                        )
                except Exception:
                    app.logger.exception(
                        "Detector de canto falhou no job %s; usando stem vocal inteiro", job_id
                    )
                    job.options = {
                        **job.options,
                        "vad_status": "music_detector_fallback",
                        "vad_time_map": [],
                    }
            else:
                job.options = {**job.options, "vad_status": "skipped"}
            edge_padding_ms = 1_000
            inference_audio_path = add_edge_silence(
                inference_audio_path,
                str(Path(job.media_path).parent),
                seconds=edge_padding_ms / 1000,
            )
            job.options = {**job.options, "edge_padding_ms": edge_padding_ms}
            set_job_status(
                job,
                "queued",
                current_step="chunking_audio",
                progress=32,
            )
            chunks = chunk_audio(
                inference_audio_path,
                str(Path(job.media_path).parent),
                chunk_seconds=job.options.get(
                    "chunk_seconds", app.config.get("AUDIO_CHUNK_SECONDS", 45)
                ),
                overlap_seconds=app.config.get("AUDIO_CHUNK_OVERLAP_SECONDS", 2),
            )
            save_audio_chunks(job, chunks)
            set_job_status(
                job,
                "queued",
                current_step="chunks_ready",
                progress=40,
            )
            if not chunks:
                raise RuntimeError("Nenhum chunk foi criado para a mídia")

            if job.options.get("asr_backend") == "qwen3":
                transcriber = Qwen3ASR(
                    model_name=app.config.get("QWEN3_MODEL", "Qwen/Qwen3-ASR-0.6B"),
                    aligner_name=app.config.get("QWEN3_ALIGNER_MODEL", "Qwen/Qwen3-ForcedAligner-0.6B"),
                    device=app.config.get("QWEN3_DEVICE", "cpu"),
                )
            else:
                transcriber = WhisperASR(
                    model_name=app.config.get("WHISPER_MODEL", "small"),
                    device=app.config.get("WHISPER_DEVICE", "cpu"),
                    compute_type=app.config.get("WHISPER_COMPUTE_TYPE", "int8"),
                    beam_size=app.config.get("WHISPER_BEAM_SIZE", 5),
                    download_root=app.config.get("WHISPER_DOWNLOAD_ROOT", "models_cache"),
                )
            set_job_status(
                job,
                "processing",
                current_step="transcribing",
                progress=40,
            )
            language = job.options.get("language", "auto")
            for index, chunk in enumerate(chunks):
                result = transcriber.transcribe_chunk(chunk["path"], language)
                raw_segments = [
                    {
                        **segment,
                        "chunk_index": chunk["index"],
                        "chunk_start_ms": chunk["start_ms"],
                        "detected_language": result["detected_language"],
                        "source": audio_source,
                    }
                    for segment in result["segments"]
                ]
                completed = index + 1
                progress = 40 + round(completed / len(chunks) * 40)
                save_chunk_transcription(
                    job,
                    raw_segments,
                    detected_language=result["detected_language"],
                    language_probability=result["language_probability"],
                    chunks_completed=completed,
                    progress=progress,
                )

            set_job_status(
                job,
                "processing",
                current_step="transcription_complete",
                progress=80,
            )
            set_job_status(
                job,
                "processing",
                current_step="merging_segments",
                progress=82,
            )
            merged_segments = merge_segments(job)
            for segment in merged_segments:
                segment["source"] = "asr"
                segment["audio_source"] = audio_source
                segment["alignment_status"] = segment.get(
                    "alignment_status",
                    "aligned" if job.options.get("asr_backend") == "qwen3" else "asr_timestamp",
                )
            known_lyrics = job.options.get("known_lyrics", "").strip()
            if known_lyrics and job.options.get("asr_backend") == "qwen3":
                if audio_info["duration_seconds"] <= 300:
                    try:
                        language_for_alignment = job.detected_language or language
                        if language_for_alignment != "auto":
                            aligned_lyrics = transcriber.align_text(
                                inference_audio_path, known_lyrics, language_for_alignment
                            )
                            offset_ms = round((job.audio_offset_seconds or 0) * 1000)
                            vad_time_map = job.options.get("vad_time_map") or []
                            edge_padding_ms = int(job.options.get("edge_padding_ms", 0))
                            restored_lyrics = []
                            for word in aligned_lyrics:
                                compact_start = word["start_ms"] - edge_padding_ms
                                compact_end = word["end_ms"] - edge_padding_ms
                                if vad_time_map:
                                    source_start = map_compact_time(compact_start, vad_time_map, is_end=False)
                                    source_end = map_compact_time(compact_end, vad_time_map, is_end=True)
                                    if source_start is None or source_end is None or source_end <= source_start:
                                        continue
                                else:
                                    source_start, source_end = compact_start, compact_end
                                if source_start < 0 or source_end <= source_start:
                                    continue
                                word["start_ms"] = min(source_start + offset_ms, round(job.media_duration_seconds * 1000))
                                word["end_ms"] = min(source_end + offset_ms, round(job.media_duration_seconds * 1000))
                                if word["end_ms"] <= word["start_ms"]:
                                    continue
                                word["source"] = "known_lyrics"
                                word["audio_source"] = audio_source
                                restored_lyrics.append(word)
                            job.options = {
                                **job.options,
                                "known_lyrics_segments": restored_lyrics,
                            }
                        else:
                            app.logger.warning("Alinhamento da letra ignorado: idioma não identificado no job %s", job_id)
                    except Exception:
                        app.logger.exception("Falha ao alinhar a letra fornecida no job %s", job_id)
                else:
                    app.logger.warning("Alinhamento da letra ignorado: áudio excede 5 minutos no job %s", job_id)
            if "vad_time_map" in job.options:
                job.options = {key: value for key, value in job.options.items() if key != "vad_time_map"}
            save_merged_transcript(job, merged_segments)
            complete_transcript_job(job)
            try:
                cleanup_job_directory(
                    job.id,
                    job.media_path,
                    app.config["UPLOAD_DIR"],
                    keep_source=False,
                )
                clear_job_artifact_metadata(job, keep_source=False)
            except Exception:
                app.logger.exception("Falha ao limpar arquivos do job concluído %s", job_id)
            return {
                "status": "completed",
                "job_id": job_id,
                "chunk_count": len(chunks),
                "segment_count": len(merged_segments),
            }
        except Exception:
            app.logger.exception("Falha no pipeline de transcrição do job %s", job_id)
            set_job_status(
                job,
                "failed",
                current_step="failed",
                error_message="Falha ao preparar o áudio. Consulte os logs do worker.",
            )
            try:
                keep_source = job.retry_count < app.config["MAX_JOB_RETRIES"]
                cleanup_job_directory(
                    job.id,
                    job.media_path,
                    app.config["UPLOAD_DIR"],
                    keep_source=keep_source,
                )
                clear_job_artifact_metadata(
                    job,
                    keep_source=keep_source,
                    clear_transcript=True,
                )
            except Exception:
                app.logger.exception("Falha ao limpar arquivos do job falho %s", job_id)
            raise
