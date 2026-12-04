"""Operações de leitura e escrita do registro de jobs."""

from app.extensions import db
from app.models import Job, utc_now


def create_job(options: dict, *, job_id: str, media: dict) -> Job:
    """Persiste um job novo na fila lógica, ainda sem iniciar processamento."""
    job = Job(id=job_id, options=options, status="queued", progress=0, **media)
    db.session.add(job)
    db.session.commit()
    return job


def get_job(job_id: str) -> Job | None:
    """Busca um job por identificador."""
    return db.session.get(Job, job_id)


def set_job_status(
    job: Job,
    status: str,
    *,
    current_step: str | None = None,
    progress: int | None = None,
    error_message: str | None = None,
) -> Job:
    """Atualiza o estado e seus horários, validando as transições permitidas."""
    transitions = {
        "queued": {"processing", "failed"},
        "processing": {"completed", "failed"},
        "completed": set(),
        "failed": set(),
    }
    if status != job.status and status not in transitions.get(job.status, set()):
        raise ValueError(f"Transição de status inválida: {job.status} -> {status}")
    if progress is not None and not 0 <= progress <= 100:
        raise ValueError("O progresso deve estar entre 0 e 100")

    now = utc_now()
    job.status = status
    job.current_step = current_step
    if progress is not None:
        job.progress = progress
    job.error_message = error_message[:500] if error_message else None
    if status == "processing" and job.started_at is None:
        job.started_at = now
    if status in {"completed", "failed"}:
        job.finished_at = now

    db.session.commit()
    return job
