"""Publicação de tarefas na fila Redis/RQ."""

from flask import current_app
from redis import Redis
from rq import Queue

from workers.tasks import prepare_audio_job, reprocess_low_confidence, transcribe_selected_chunks


def enqueue_audio_preparation(job_id: str, *, attempt: int = 0) -> None:
    """Enfileira a preparação do áudio sem executar FFmpeg na requisição web."""
    connection = Redis.from_url(current_app.config["REDIS_URL"], socket_connect_timeout=3)
    try:
        connection.ping()
        queue = Queue(current_app.config["RQ_QUEUE_NAME"], connection=connection)
        queue.enqueue(
            prepare_audio_job,
            job_id,
            job_id=f"prepare-audio-{job_id}-attempt-{attempt}",
            job_timeout=current_app.config["RQ_JOB_TIMEOUT_SECONDS"],
            result_ttl=3600,
            failure_ttl=24 * 3600,
        )
    finally:
        connection.close()


def enqueue_chunk_transcription(job_id: str) -> None:
    """Enfileira o ASR depois da revisão manual ou seleção automática dos chunks."""
    connection = Redis.from_url(current_app.config["REDIS_URL"], socket_connect_timeout=3)
    try:
        connection.ping()
        queue = Queue(current_app.config["RQ_QUEUE_NAME"], connection=connection)
        queue.enqueue(
            transcribe_selected_chunks,
            job_id,
            job_id=f"transcribe-selected-{job_id}",
            job_timeout=current_app.config["RQ_JOB_TIMEOUT_SECONDS"],
            result_ttl=3600,
            failure_ttl=24 * 3600,
        )
    finally:
        connection.close()


def enqueue_reprocess(job_id: str) -> None:
    """Enfileira uma revisão de regiões de baixa confiança."""
    connection = Redis.from_url(current_app.config["REDIS_URL"], socket_connect_timeout=3)
    try:
        connection.ping()
        queue = Queue(current_app.config["RQ_QUEUE_NAME"], connection=connection)
        queue.enqueue(
            reprocess_low_confidence,
            job_id,
            job_id=f"reprocess-asr-{job_id}",
            job_timeout=current_app.config["RQ_JOB_TIMEOUT_SECONDS"],
            result_ttl=3600,
            failure_ttl=24 * 3600,
        )
    finally:
        connection.close()
