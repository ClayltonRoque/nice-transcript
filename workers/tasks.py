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
from models.whisper_asr import WhisperASR
from pipeline.merge_segments import merge_segments
from storage.cleanup import cleanup_job_directory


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
            output_path = str(Path(job.media_path).parent / "audio-16khz-mono.wav")
            audio_info = extract_audio(
                job.media_path,
                output_path,
                job.audio_stream_index,
                timeout_seconds=max(60, app.config["RQ_JOB_TIMEOUT_SECONDS"] - 60),
            )
            save_audio_artifact(job, audio_info, job.audio_offset_seconds or 0.0)
            set_job_status(
                job,
                "queued",
                current_step="chunking_audio",
                progress=30,
            )
            chunks = chunk_audio(
                audio_info["path"],
                str(Path(job.media_path).parent),
                chunk_seconds=app.config.get("AUDIO_CHUNK_SECONDS", 45),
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
