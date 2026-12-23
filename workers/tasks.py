"""Tarefas executadas pelos workers RQ."""

import gc
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from flask import current_app

from app import create_app
from app.jobs.repository import (
    create_reprocess_job,
    get_job,
    complete_transcript_job,
    save_audio_artifact,
    save_audio_chunks,
    save_chunk_selection,
    save_merged_transcript,
    save_chunk_transcription,
    save_reprocess_result,
    set_job_status,
)
from pipeline.audio_extract import extract_audio
from pipeline.chunk_audio import chunk_audio, crop_audio_chunk
from pipeline.audio_padding import add_edge_silence
from models.whisper_asr import WhisperASR
from models.qwen3_asr import Qwen3ASR
from pipeline.merge_segments import merge_segments
from pipeline.asr_quality import enrich_segment_quality
from pipeline.reprocess_windows import build_reprocess_windows
from pipeline.vocal_separation import separate_vocals
from pipeline.vad_trim import map_compact_time, trim_silence
from pipeline.music_vad import trim_music_vocals


def prepare_audio_job(job_id: str) -> dict:
    """Prepara os chunks e inicia o ASR após seleção manual ou automática."""
    app = create_app()
    with app.app_context():
        job = get_job(job_id)
        if job is None:
            return {"status": "missing", "job_id": job_id}
        if job.current_step == "chunks_ready" and job.chunks:
            return {"status": "chunks_ready", "job_id": job_id, "chunk_count": len(job.chunks)}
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
            use_vad = job.options.get("use_vad", True) and job.options.get(
                "mode", "speech"
            ) not in {"music", "sync"}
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
                    padding_seconds=app.config.get("SILERO_VAD_PADDING_SECONDS", 0.5),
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
                        "vad_status": (
                            "music_vocals_trimmed"
                            if vocal_result["trimmed"] and vocal_result.get("detector") == "elemusic"
                            else "music_vocals_energy_trimmed"
                            if vocal_result["trimmed"]
                            else "music_no_vocals_fallback"
                        ),
                        "vad_detector": vocal_result.get("detector"),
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
            if not chunks:
                raise RuntimeError("Nenhum chunk foi criado para a mídia")

            job.options = {
                **job.options,
                "inference_audio_path": inference_audio_path,
                "audio_source": audio_source,
            }
            if job.options.get("auto_select_chunks"):
                selection = [
                    {
                        "index": int(chunk["index"]),
                        "start_ms": 0,
                        "end_ms": int(chunk["duration_ms"]),
                    }
                    for chunk in chunks
                ]
                save_chunk_selection(job, selection)
                set_job_status(job, "queued", current_step="transcription_queued", progress=40)
                # Importação local evita o ciclo workers.queue -> workers.tasks.
                from workers.queue import enqueue_chunk_transcription

                enqueue_chunk_transcription(job.id)
                return {
                    "status": "transcription_queued",
                    "job_id": job_id,
                    "chunk_count": len(chunks),
                }
            set_job_status(job, "queued", current_step="chunks_ready", progress=40)
            return {"status": "chunks_ready", "job_id": job_id, "chunk_count": len(chunks)}
        except Exception:
            app.logger.exception("Falha no pipeline de transcrição do job %s", job_id)
            set_job_status(
                job,
                "failed",
                current_step="failed",
                error_message="Falha ao preparar o áudio. Consulte os logs do worker.",
            )
            raise


def _schedule_automatic_reprocessing(job, segments: list[dict]) -> bool:
    """Agenda reprocessamento das regiões incertas após concluir a transcrição."""
    if not job.options.get("reprocess_at_end"):
        return False
    segment_ids = [
        int(segment["id"])
        for segment in segments
        if segment.get("quality_level") in {"attention", "critical"}
    ][:20]
    if not segment_ids:
        return False

    review_job = create_reprocess_job(
        job,
        job_id=str(uuid4()),
        options={
            "reprocess_parent_id": job.id,
            "reprocess_segment_ids": segment_ids,
            "reprocess_context_ms": 1500,
            "reprocess_automatic": True,
            "asr_backend": job.options.get("asr_backend", "whisper"),
            "whisper_model": job.options.get("whisper_model", "large"),
            "qwen_model": job.options.get("qwen_model", "1.7b"),
            "language": job.options.get("language", "auto"),
        },
    )
    try:
        from workers.queue import enqueue_reprocess

        enqueue_reprocess(review_job.id)
        job.options = {
            **job.options,
            "automatic_reprocess_job_id": review_job.id,
            "automatic_reprocess_segment_ids": segment_ids,
        }
        from app.extensions import db

        db.session.commit()
        return True
    except Exception:
        from app.extensions import db

        db.session.delete(review_job)
        db.session.commit()
        current_app.logger.exception(
            "Não foi possível agendar o reprocessamento automático do job %s",
            job.id,
        )
        return False


def transcribe_selected_chunks(job_id: str) -> dict:
    """Transcreve somente os trechos e intervalos selecionados pelo usuário."""
    app = create_app()
    with app.app_context():
        job = get_job(job_id)
        if job is None:
            return {"status": "missing", "job_id": job_id}
        if job.current_step != "transcription_queued":
            return {"status": job.current_step, "job_id": job_id}
        try:
            selection = {int(item["index"]): item for item in job.options.get("chunk_selection", [])}
            chunks = []
            selected_dir = Path(job.media_path).parent / "chunks-selected"
            selected_dir.mkdir(exist_ok=True)
            for chunk in job.chunks or []:
                item = selection.get(int(chunk["index"]))
                updated = {**chunk, "selected": item is not None}
                if item is not None:
                    start_ms, end_ms = int(item["start_ms"]), int(item["end_ms"])
                    selected_path = selected_dir / f"chunk_{int(chunk['index']):04d}.wav"
                    updated.update({
                        "selection_start_ms": start_ms,
                        "selection_end_ms": end_ms,
                        "processing_start_ms": int(chunk["start_ms"]) + start_ms,
                        "processing_end_ms": int(chunk["start_ms"]) + end_ms,
                        "selected_path": crop_audio_chunk(chunk["path"], str(selected_path), start_ms, end_ms),
                    })
                chunks.append(updated)
            job.chunks = chunks
            set_job_status(job, "processing", current_step="preparing_selected_chunks", progress=42)

            config = app.config
            if job.options.get("asr_backend") == "qwen3":
                qwen_model_name = config.get(
                    "QWEN3_MODEL_0_6B" if job.options.get("qwen_model") == "0.6b" else "QWEN3_MODEL_1_7B",
                    config.get("QWEN3_MODEL", "Qwen/Qwen3-ASR-1.7B"),
                )
                transcriber = Qwen3ASR(
                    model_name=qwen_model_name,
                    aligner_name=config.get("QWEN3_ALIGNER_MODEL", "Qwen/Qwen3-ForcedAligner-0.6B"),
                    device=config.get("QWEN3_DEVICE", "cpu"),
                    dtype=config.get("QWEN3_DTYPE", "bfloat16"),
                    max_inference_batch_size=config.get("QWEN3_MAX_INFERENCE_BATCH_SIZE", 1),
                    max_new_tokens=config.get("QWEN3_MAX_NEW_TOKENS", 512),
                )
            else:
                transcriber = WhisperASR(
                    model_name=job.options.get("whisper_model", config.get("WHISPER_MODEL", "large")),
                    device=config.get("WHISPER_DEVICE", "cpu"),
                    compute_type=config.get("WHISPER_COMPUTE_TYPE", "int8"),
                    beam_size=config.get("WHISPER_BEAM_SIZE", 5),
                    download_root=config.get("WHISPER_DOWNLOAD_ROOT", "models_cache"),
                )
            selected_chunks = [chunk for chunk in chunks if chunk.get("selected")]
            set_job_status(job, "processing", current_step="transcribing", progress=45)
            language = job.options.get("language", "auto")
            audio_source = job.options.get("audio_source", "original")
            job.raw_segments = []
            for index, chunk in enumerate(selected_chunks):
                result = transcriber.transcribe_chunk(chunk["selected_path"], language)
                raw_segments = [{
                    **segment,
                    "chunk_index": chunk["index"],
                    "chunk_start_ms": chunk["start_ms"],
                    "detected_language": result["detected_language"],
                    "source": audio_source,
                } for segment in result["segments"]]
                raw_segments = [
                    enrich_segment_quality(
                        segment,
                        backend=job.options.get("asr_backend", "whisper"),
                    )
                    for segment in raw_segments
                ]
                save_chunk_transcription(
                    job, raw_segments,
                    detected_language=result["detected_language"],
                    language_probability=result["language_probability"],
                    chunks_completed=index + 1,
                    progress=45 + round((index + 1) / len(selected_chunks) * 35),
                )
            set_job_status(job, "processing", current_step="transcription_complete", progress=82)
            set_job_status(job, "processing", current_step="merging_segments", progress=85)
            merged_segments = merge_segments(job)
            for segment in merged_segments:
                segment["source"] = "asr"
                segment["audio_source"] = audio_source
                segment["alignment_status"] = "aligned" if job.options.get("asr_backend") == "qwen3" else "asr_timestamp"

            known_lyrics = job.options.get("known_lyrics", "").strip()
            full_selection = len(selected_chunks) == len(chunks) and all(
                chunk.get("selection_start_ms", 0) == 0
                and chunk.get("selection_end_ms", chunk["duration_ms"]) == chunk["duration_ms"]
                for chunk in selected_chunks
            )
            if (
                known_lyrics
                and job.options.get("asr_backend") == "qwen3"
                and full_selection
                and job.media_duration_seconds <= 300
            ):
                # Letra conhecida é alinhada ao áudio integral preparado; seleções parciais não
                # correspondem à mesma linha do tempo e, portanto, não podem usar esse alinhamento.
                if (job.detected_language or language) != "auto":
                    try:
                        aligned = transcriber.align_text(
                            job.options["inference_audio_path"], known_lyrics,
                            job.detected_language or language,
                        )
                        offset_ms = round((job.audio_offset_seconds or 0) * 1000)
                        time_map = job.options.get("vad_time_map") or []
                        edge = int(job.options.get("edge_padding_ms", 0))
                        restored = []
                        for word in aligned:
                            compact_start, compact_end = word["start_ms"] - edge, word["end_ms"] - edge
                            source_start = map_compact_time(compact_start, time_map, is_end=False) if time_map else compact_start
                            source_end = map_compact_time(compact_end, time_map, is_end=True) if time_map else compact_end
                            if source_start is None or source_end is None or source_end <= source_start:
                                continue
                            word["start_ms"] = max(0, source_start + offset_ms)
                            word["end_ms"] = min(source_end + offset_ms, round(job.media_duration_seconds * 1000))
                            word.update(source="known_lyrics", audio_source=audio_source)
                            restored.append(word)
                        job.options = {**job.options, "known_lyrics_segments": restored}
                    except Exception:
                        app.logger.exception("Falha ao alinhar a letra fornecida no job %s", job_id)
                else:
                    app.logger.warning("Alinhamento da letra ignorado: idioma não identificado no job %s", job_id)
            elif known_lyrics and job.options.get("asr_backend") == "qwen3":
                app.logger.info("Alinhamento da letra ignorado por limite de duração ou seleção parcial no job %s", job_id)

            # Libera ASR e ForcedAligner antes de o worker aceitar outro job.
            del transcriber
            gc.collect()
            save_merged_transcript(job, merged_segments)
            complete_transcript_job(job)
            _schedule_automatic_reprocessing(job, merged_segments)
            return {"status": "completed", "job_id": job_id, "chunk_count": len(selected_chunks), "segment_count": len(merged_segments)}
        except Exception:
            app.logger.exception("Falha ao transcrever chunks selecionados no job %s", job_id)
            set_job_status(job, "failed", current_step="failed", error_message="Falha ao transcrever os trechos selecionados. Consulte os logs do worker.")
            raise


def reprocess_low_confidence(job_id: str) -> dict:
    """Reprocessa janelas selecionadas e salva alternativas para revisão do usuário."""
    app = create_app()
    with app.app_context():
        review_job = get_job(job_id)
        if review_job is None:
            return {"status": "missing", "job_id": job_id}
        if review_job.current_step != "reprocess_queued":
            return {"status": review_job.current_step, "job_id": job_id}
        parent_id = review_job.options.get("reprocess_parent_id")
        parent = get_job(parent_id)
        if parent is None:
            raise RuntimeError("Job original do reprocessamento não foi encontrado")

        try:
            source_segments = {
                int(segment["id"]): segment for segment in parent.transcript_segments or []
            }
            selected_ids = [int(value) for value in review_job.options.get("reprocess_segment_ids", [])]
            context_ms = int(review_job.options.get("reprocess_context_ms", 1500))
            selected_segments = [source_segments[segment_id] for segment_id in selected_ids]
            windows = build_reprocess_windows(selected_segments, context_ms=context_ms)
            time_map = parent.options.get("vad_time_map") or []
            audio_source = parent.options.get("audio_source", "original")
            inference_path = parent.options.get("inference_audio_path")
            source_path = inference_path or parent.audio_path
            if not source_path or not Path(source_path).is_file():
                raise RuntimeError("O áudio preparado não está disponível para reprocessamento")
            if (time_map or audio_source == "vocal_stem") and not inference_path:
                raise RuntimeError("O áudio preparado para este job não está disponível")
            output_dir = Path(parent.media_path).parent / "reprocess"
            output_dir.mkdir(exist_ok=True)
            config = app.config
            backend = review_job.options.get("asr_backend", parent.options.get("asr_backend", "whisper"))
            if backend == "qwen3":
                qwen_model_name = config.get(
                    "QWEN3_MODEL_0_6B" if review_job.options.get("qwen_model") == "0.6b" else "QWEN3_MODEL_1_7B",
                    config.get("QWEN3_MODEL", "Qwen/Qwen3-ASR-1.7B"),
                )
                transcriber = Qwen3ASR(
                    model_name=qwen_model_name,
                    aligner_name=config.get("QWEN3_ALIGNER_MODEL", "Qwen/Qwen3-ForcedAligner-0.6B"),
                    device=config.get("QWEN3_DEVICE", "cpu"),
                    dtype=config.get("QWEN3_DTYPE", "bfloat16"),
                    max_inference_batch_size=config.get("QWEN3_MAX_INFERENCE_BATCH_SIZE", 1),
                    max_new_tokens=config.get("QWEN3_MAX_NEW_TOKENS", 512),
                )
            else:
                transcriber = WhisperASR(
                    model_name=review_job.options.get("whisper_model", config.get("WHISPER_MODEL", "large")),
                    device=config.get("WHISPER_DEVICE", "cpu"),
                    compute_type=config.get("WHISPER_COMPUTE_TYPE", "int8"),
                    beam_size=config.get("WHISPER_BEAM_SIZE", 5),
                    download_root=config.get("WHISPER_DOWNLOAD_ROOT", "models_cache"),
                )

            offset_ms = round((parent.audio_offset_seconds or 0.0) * 1000)
            edge_padding_ms = int(parent.options.get("edge_padding_ms", 0))
            inference_is_compact = bool(time_map or audio_source == "vocal_stem")
            uses_prepared_audio = bool(inference_path)
            candidates = []
            for index, window in enumerate(windows):
                start_ms = max(0, int(window["start_ms"]) - offset_ms)
                end_ms = int(window["end_ms"]) - offset_ms
                if inference_is_compact and time_map:
                    from pipeline.vad_trim import map_source_time

                    mapped_start = map_source_time(start_ms, time_map, is_end=False)
                    mapped_end = map_source_time(end_ms, time_map, is_end=True)
                    if mapped_start is None or mapped_end is None:
                        continue
                    start_ms, end_ms = mapped_start + edge_padding_ms, mapped_end + edge_padding_ms
                elif inference_is_compact:
                    start_ms += edge_padding_ms
                    end_ms += edge_padding_ms
                elif uses_prepared_audio:
                    start_ms += edge_padding_ms
                    end_ms += edge_padding_ms
                input_path = output_dir / f"{review_job.id}-{index:04d}.wav"
                crop_audio_chunk(source_path, str(input_path), start_ms, end_ms)
                result = transcriber.transcribe_chunk(str(input_path), review_job.options.get("language", "auto"))
                for candidate_index, raw in enumerate(result["segments"]):
                    compact_start = start_ms + int(raw["start_ms"])
                    compact_end = start_ms + int(raw["end_ms"])
                    if inference_is_compact and time_map:
                        from pipeline.vad_trim import map_compact_time

                        restored_start = map_compact_time(compact_start - edge_padding_ms, time_map, is_end=False)
                        restored_end = map_compact_time(compact_end - edge_padding_ms, time_map, is_end=True)
                        if restored_start is None or restored_end is None:
                            continue
                        global_start = restored_start + offset_ms
                        global_end = restored_end + offset_ms
                    else:
                        global_start = compact_start - edge_padding_ms + offset_ms if uses_prepared_audio else compact_start + offset_ms
                        global_end = compact_end - edge_padding_ms + offset_ms if uses_prepared_audio else compact_end + offset_ms
                    target_id = min(
                        window["segment_ids"],
                        key=lambda segment_id: abs(
                            ((source_segments[segment_id]["start_ms"] + source_segments[segment_id]["end_ms"]) / 2)
                            - ((global_start + global_end) / 2)
                        ),
                    )
                    candidate = {
                        **raw,
                        "id": f"{review_job.id}:{index}:{candidate_index}",
                        "replacement_for": target_id,
                        "start_ms": global_start,
                        "end_ms": global_end,
                        "detected_language": result["detected_language"],
                        "source": "reprocess",
                    }
                    candidates.append(enrich_segment_quality(candidate, backend=backend))
                review_job.progress = 45 + round((index + 1) / len(selected_ids) * 50)
                review_job.current_step = "reprocessing"
                review_job.status = "processing"
                review_job.started_at = review_job.started_at or datetime.now(timezone.utc)
                from app.extensions import db

                db.session.commit()
            del transcriber
            gc.collect()
            save_reprocess_result(review_job, candidates)
            if review_job.options.get("reprocess_automatic"):
                original = list(parent.transcript_segments or [])
                replacement_by_source = {}
                for candidate in candidates:
                    replacement_by_source.setdefault(int(candidate["replacement_for"]), []).append(candidate)
                revised = []
                for segment in original:
                    replacements = replacement_by_source.get(int(segment["id"]))
                    if replacements:
                        for replacement in replacements:
                            revised.append({
                                **replacement,
                                "id": segment["id"],
                                "replacement_for": None,
                                "reprocess_job_id": review_job.id,
                            })
                    else:
                        revised.append(segment)
                history = list(parent.options.get("transcript_revisions", []))
                if not history:
                    history.append({
                        "revision_id": str(uuid4()),
                        "type": "original",
                        "segments": original,
                    })
                history.append({
                    "revision_id": str(uuid4()),
                    "type": "automatic",
                    "job_id": review_job.id,
                    "segments": original,
                })
                parent.options = {**parent.options, "transcript_revisions": history[-5:]}
                parent.transcript_segments = sorted(
                    revised,
                    key=lambda segment: (segment["start_ms"], segment["end_ms"]),
                )
                for index, segment in enumerate(parent.transcript_segments, start=1):
                    segment["id"] = index
                from app.extensions import db

                db.session.commit()
            return {"status": "completed", "job_id": job_id, "segment_count": len(candidates)}
        except Exception:
            app.logger.exception("Falha no reprocessamento do job %s", job_id)
            set_job_status(review_job, "failed", current_step="failed", error_message="Falha ao reprocessar as regiões selecionadas.")
            raise
