"""Tarefas executadas pelos workers RQ."""

from pathlib import Path

from app import create_app
from app.jobs.repository import get_job, save_audio_artifact, set_job_status
from pipeline.audio_extract import extract_audio


def prepare_audio_job(job_id: str) -> dict:
    """Prepara o áudio de um job e persiste progresso e metadados."""
    app = create_app()
    with app.app_context():
        job = get_job(job_id)
        if job is None:
            return {"status": "missing", "job_id": job_id}
        if job.audio_path:
            return {"status": "already_prepared", "job_id": job_id}
        if job.status != "queued":
            return {"status": job.status, "job_id": job_id}

        set_job_status(
            job,
            "queued",
            current_step="extracting_audio",
            progress=10,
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
                current_step="audio_prepared",
                progress=20,
            )
            return {"status": "audio_prepared", "job_id": job_id}
        except Exception:
            app.logger.exception("Falha na preparação de áudio do job %s", job_id)
            set_job_status(
                job,
                "failed",
                current_step="failed",
                error_message="Falha ao preparar o áudio. Consulte os logs do worker.",
            )
            raise
