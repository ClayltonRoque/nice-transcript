"""Operações de leitura e escrita do registro de jobs."""

from pathlib import Path

from app.extensions import db
from app.models import Job, utc_now


def create_job(options: dict, *, job_id: str, media: dict) -> Job:
    """Persiste um job novo na fila lógica, ainda sem iniciar processamento."""
    job = Job(
        id=job_id,
        options=options,
        status="queued",
        current_step="queued",
        progress=5,
        **media,
    )
    db.session.add(job)
    db.session.commit()
    return job


def create_reprocess_job(parent: Job, *, job_id: str, options: dict) -> Job:
    """Cria um job filho que mantém o resultado original intacto."""
    job = Job(
        id=job_id,
        options=options,
        status="queued",
        current_step="reprocess_queued",
        progress=5,
        original_filename=parent.original_filename,
        media_path=parent.media_path,
        media_size_bytes=parent.media_size_bytes,
        media_duration_seconds=parent.media_duration_seconds,
        media_format=parent.media_format,
        has_video=parent.has_video,
        audio_stream_index=parent.audio_stream_index,
        audio_path=parent.audio_path,
        audio_duration_seconds=parent.audio_duration_seconds,
        audio_offset_seconds=parent.audio_offset_seconds,
        audio_sample_rate=parent.audio_sample_rate,
        audio_channels=parent.audio_channels,
        audio_prepared_at=parent.audio_prepared_at,
    )
    db.session.add(job)
    db.session.commit()
    return job


def get_job(job_id: str) -> Job | None:
    """Busca um job por identificador."""
    return db.session.get(Job, job_id)


def find_completed_cached_job(processing_cache_key: str) -> Job | None:
    """Encontra resultado concluído cujo arquivo-fonte e artefatos ainda existem."""
    candidates = (
        Job.query.filter_by(processing_cache_key=processing_cache_key, status="completed")
        .order_by(Job.finished_at.desc())
        .all()
    )
    for candidate in candidates:
        if not candidate.media_path or not Path(candidate.media_path).is_file():
            continue
        if not candidate.audio_path or not Path(candidate.audio_path).is_file():
            continue
        if not candidate.chunks or any(
            not chunk.get("path") or not Path(chunk["path"]).is_file()
            for chunk in candidate.chunks
        ):
            continue
        return candidate
    return None


def delete_job(job: Job) -> None:
    """Apaga o registro quando não foi possível publicar seu trabalho na fila."""
    db.session.delete(job)
    db.session.commit()


def save_audio_artifact(job: Job, audio_info: dict, offset_seconds: float) -> Job:
    """Registra o WAV derivado e seu offset na linha do tempo da mídia."""
    job.audio_path = audio_info["path"]
    job.audio_duration_seconds = audio_info["duration_seconds"]
    job.audio_offset_seconds = offset_seconds
    job.audio_sample_rate = audio_info["sample_rate"]
    job.audio_channels = audio_info["channels"]
    job.audio_prepared_at = utc_now()
    db.session.commit()
    return job


def save_audio_chunks(job: Job, chunks: list[dict]) -> Job:
    """Persiste metadados de chunks sem expor caminhos locais na API."""
    job.chunks = chunks
    db.session.commit()
    return job


def save_chunk_selection(job: Job, selection: list[dict]) -> Job:
    """Persiste os índices e cortes locais escolhidos antes do ASR."""
    job.options = {**job.options, "chunk_selection": selection}
    job.raw_segments = []
    job.chunks_completed = 0
    db.session.commit()
    return job


def save_chunk_transcription(
    job: Job,
    segments: list[dict],
    *,
    detected_language: str | None,
    language_probability: float | None,
    chunks_completed: int,
    progress: int,
) -> Job:
    """Salva os resultados de um chunk e avança o progresso do job."""
    job.raw_segments = [*(job.raw_segments or []), *segments]
    job.detected_language = job.detected_language or detected_language
    if job.language_probability is None:
        job.language_probability = language_probability
    job.chunks_completed = chunks_completed
    job.status = "processing"
    job.current_step = "transcribing"
    job.progress = progress
    job.started_at = job.started_at or utc_now()
    db.session.commit()
    return job


def save_merged_transcript(job: Job, segments: list[dict]) -> Job:
    """Persiste segmentos ordenados no tempo da mídia original."""
    job.transcript_segments = segments
    job.current_step = "merge_complete"
    job.progress = 90
    db.session.commit()
    return job


def complete_transcript_job(job: Job) -> Job:
    """Marca o job como concluído após segmentos e formatos de saída estarem disponíveis."""
    if job.current_step != "merge_complete":
        raise ValueError("A transcrição precisa estar unida antes da conclusão")
    return set_job_status(
        job,
        "completed",
        current_step="export_complete",
        progress=100,
    )


def save_reprocess_result(job: Job, segments: list[dict]) -> Job:
    """Salva alternativas geradas pelo reprocessamento sem alterar o job original."""
    job.transcript_segments = segments
    job.raw_segments = segments
    job.status = "completed"
    job.current_step = "reprocess_complete"
    job.progress = 100
    job.finished_at = utc_now()
    db.session.commit()
    return job


def reset_failed_job_for_retry(
    job: Job,
    max_retries: int,
    *,
    preserve_preparation: bool = False,
) -> Job:
    """Reabre um job falho se ainda houver tentativas disponíveis."""
    if job.status != "failed":
        raise ValueError("Somente jobs falhos podem ser reenviados")
    if job.retry_count >= max_retries:
        raise ValueError("O limite de tentativas deste job foi atingido")

    job.retry_count += 1
    job.status = "queued"
    job.current_step = "queued"
    job.progress = 5
    job.error_message = None
    job.started_at = None
    job.finished_at = None
    job.raw_segments = []
    job.transcript_segments = []
    job.detected_language = None
    job.language_probability = None
    job.chunks_completed = 0
    if not preserve_preparation:
        job.options = {
            key: value for key, value in (job.options or {}).items()
            if key not in {
                "vad_status", "vad_detector", "vad_speech_regions", "vad_time_map",
                "edge_padding_ms", "inference_audio_path", "audio_source", "chunk_selection",
            }
        }
        job.chunks = []
    db.session.commit()
    return job


def clear_job_artifact_metadata(
    job: Job,
    *,
    keep_source: bool,
    clear_transcript: bool = False,
) -> Job:
    """Remove referências a arquivos derivados já apagados do disco."""
    job.audio_path = None
    job.audio_duration_seconds = None
    job.audio_sample_rate = None
    job.audio_channels = None
    job.audio_prepared_at = None
    job.chunks = []
    job.raw_segments = []
    if clear_transcript:
        job.transcript_segments = []
    if not keep_source:
        job.media_path = ""
    db.session.commit()
    return job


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
    if (status == "processing" or current_step == "extracting_audio") and job.started_at is None:
        job.started_at = now
    if status in {"completed", "failed"}:
        job.finished_at = now

    db.session.commit()
    return job
