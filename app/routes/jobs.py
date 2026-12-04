"""Rotas de criação de jobs de transcrição."""

import os
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request
from werkzeug.utils import secure_filename

from app.jobs.repository import create_job, get_job, save_audio_artifact
from pipeline.audio_extract import (
    AudioExtractionError,
    AudioExtractorUnavailable,
    extract_audio,
)
from pipeline.media_probe import (
    EXTENSION_FORMATS,
    MediaProbeError,
    MediaProbeUnavailable,
    probe_media,
)


jobs_bp = Blueprint("jobs", __name__, url_prefix="/api/jobs")
ALLOWED_MODES = {"speech"}
ALLOWED_BACKENDS = {"whisper"}
ALLOWED_OUTPUTS = {"txt", "srt"}


def _error(message: str, status: int):
    return jsonify(error={"message": message}), status


@jobs_bp.get("/<job_id>")
def get_job_status(job_id: str):
    """Retorna o estado e o progresso atual de um job."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    return jsonify(job=job.to_dict()), 200


@jobs_bp.post("")
def create_upload_job():
    """Valida e armazena uma mídia, criando um job em estado queued."""
    media_file = request.files.get("file")
    if media_file is None or not media_file.filename:
        return _error("Envie um arquivo no campo 'file'.", 400)

    original_filename = secure_filename(media_file.filename)
    extension = Path(original_filename).suffix.lower()
    if extension not in EXTENSION_FORMATS:
        return _error("Formato de arquivo não suportado.", 415)

    mode = request.form.get("mode", "speech").strip().lower()
    backend = request.form.get("asr_backend", "whisper").strip().lower()
    output_format = request.form.get("output_format", "srt").strip().lower()
    language = request.form.get("language", "pt").strip().lower()
    if mode not in ALLOWED_MODES:
        return _error("O MVP aceita apenas o modo 'speech'.", 400)
    if backend not in ALLOWED_BACKENDS:
        return _error("Backend ASR não suportado nesta versão.", 400)
    if output_format not in ALLOWED_OUTPUTS:
        return _error("Formato de saída não suportado nesta versão.", 400)
    if not language or len(language) > 20:
        return _error("Idioma inválido.", 400)

    job_id = str(uuid4())
    upload_root = os.path.abspath(current_app.config["UPLOAD_DIR"])
    job_dir = os.path.join(upload_root, job_id)
    os.makedirs(job_dir, mode=0o700, exist_ok=False)
    media_path = os.path.join(job_dir, f"source{extension}")

    try:
        media_file.save(media_path)
        media_size = os.path.getsize(media_path)
        if media_size == 0:
            raise MediaProbeError("O arquivo enviado está vazio")
        if media_size > current_app.config["MAX_CONTENT_LENGTH"]:
            raise MediaProbeError("O arquivo ultrapassa o limite de tamanho permitido")

        probe = probe_media(media_path, extension)
        if probe["duration_seconds"] > current_app.config["MAX_MEDIA_DURATION_SECONDS"]:
            raise MediaProbeError("A mídia ultrapassa o limite de duração permitido")

        audio_path = os.path.join(job_dir, "audio-16khz-mono.wav")
        audio_info = extract_audio(
            media_path,
            audio_path,
            probe["audio_stream_index"],
        )

        options = {
            "mode": mode,
            "asr_backend": backend,
            "language": language,
            "output_format": output_format,
        }
        media = {
            "original_filename": original_filename[:255],
            "media_path": media_path,
            "media_size_bytes": media_size,
            "media_duration_seconds": probe["duration_seconds"],
            "media_format": probe["format"],
            "has_video": probe["has_video"],
            "audio_stream_index": probe["audio_stream_index"],
        }
        job = create_job(options, job_id=job_id, media=media)
        save_audio_artifact(job, audio_info, probe["audio_offset_seconds"])
    except AudioExtractorUnavailable:
        _remove_job_files(job_dir)
        return _error("Serviço de extração indisponível: FFmpeg não está instalado.", 503)
    except AudioExtractionError as exc:
        _remove_job_files(job_dir)
        return _error(str(exc), 422)
    except MediaProbeUnavailable:
        _remove_job_files(job_dir)
        return _error("Serviço de inspeção indisponível: FFprobe não está instalado.", 503)
    except MediaProbeError as exc:
        _remove_job_files(job_dir)
        return _error(str(exc), 400)
    except Exception:
        _remove_job_files(job_dir)
        current_app.logger.exception("Falha ao registrar job de upload")
        return _error("Não foi possível registrar o processamento.", 500)

    return jsonify(job=job.to_dict()), 202


def _remove_job_files(job_dir: str) -> None:
    """Remove somente a pasta isolada criada para este upload."""
    try:
        path = Path(job_dir)
        if path.exists():
            for child in path.iterdir():
                child.unlink(missing_ok=True)
            path.rmdir()
    except OSError:
        current_app.logger.exception("Falha ao limpar arquivos de upload rejeitado")
