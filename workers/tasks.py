"""Tarefas executadas pelos workers RQ."""

from pathlib import Path

from app import create_app
from app.jobs.repository import (
    get_job,
    save_audio_artifact,
    save_audio_chunks,
    set_job_status,
)
from pipeline.audio_extract import extract_audio
from pipeline.chunk_audio import chunk_audio


def prepare_audio_job(job_id: str) -> dict:
    """Prepara o áudio de um job e persiste progresso e metadados."""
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
                chunk_seconds=app.config["AUDIO_CHUNK_SECONDS"],
                overlap_seconds=app.config["AUDIO_CHUNK_OVERLAP_SECONDS"],
            )
            save_audio_chunks(job, chunks)
            set_job_status(
                job,
                "queued",
                current_step="chunks_ready",
                progress=40,
            )
            return {"status": "chunks_ready", "job_id": job_id, "chunk_count": len(chunks)}
        except Exception:
            app.logger.exception("Falha na preparação de áudio do job %s", job_id)
            set_job_status(
                job,
                "failed",
                current_step="failed",
                error_message="Falha ao preparar o áudio. Consulte os logs do worker.",
            )
            raise
