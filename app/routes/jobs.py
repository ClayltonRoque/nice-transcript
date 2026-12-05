"""Rotas de criação de jobs de transcrição."""

import os
import re
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request, send_file
from app.extensions import db
from app.models import Job
from werkzeug.utils import secure_filename

from app.jobs.repository import (
    clear_job_artifact_metadata,
    create_job,
    delete_job,
    get_job,
    reset_failed_job_for_retry,
    set_job_status,
)
from pipeline.media_probe import (
    EXTENSION_FORMATS,
    MediaProbeError,
    MediaProbeUnavailable,
    probe_media,
)
from workers.queue import enqueue_audio_preparation
from pipeline.export_transcript import render_lrc, render_srt, render_txt
from storage.cleanup import cleanup_job_directory


jobs_bp = Blueprint("jobs", __name__, url_prefix="/api/jobs")
ALLOWED_MODES = {"speech", "music", "auto"}
ALLOWED_BACKENDS = {"whisper", "qwen3"}
ALLOWED_OUTPUTS = {"txt", "srt", "lrc"}


def _error(message: str, status: int):
    return jsonify(error={"message": message}), status


@jobs_bp.get("/<job_id>")
def get_job_status(job_id: str):
    """Retorna o estado e o progresso atual de um job."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    payload = job.to_dict()
    payload["retry_available"] = (
        job.status == "failed"
        and job.retry_count < current_app.config["MAX_JOB_RETRIES"]
        and bool(job.media_path)
    )
    return jsonify(job=payload), 200


@jobs_bp.post("/<job_id>/retry")
def retry_job(job_id: str):
    """Limpa artefatos parciais e reenfileira um job falho com limite controlado."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.status != "failed":
        return _error("Somente jobs falhos podem ser reenviados.", 409)
    max_retries = current_app.config["MAX_JOB_RETRIES"]
    if job.retry_count >= max_retries:
        return _error("O limite de tentativas deste job foi atingido.", 409)

    try:
        cleanup_job_directory(
            job.id,
            job.media_path,
            os.path.abspath(current_app.config["UPLOAD_DIR"]),
            keep_source=True,
        )
        clear_job_artifact_metadata(job, keep_source=True, clear_transcript=True)
        reset_failed_job_for_retry(job, max_retries)
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Não foi possível preparar o retry do job %s", job_id)
        return _error(str(exc), 409)

    try:
        enqueue_audio_preparation(job.id, attempt=job.retry_count)
    except Exception:
        job.retry_count -= 1
        set_job_status(
            job,
            "failed",
            current_step="failed",
            error_message="A fila está indisponível; tente novamente mais tarde.",
        )
        current_app.logger.exception("Não foi possível reenfileirar o job %s", job_id)
        return _error("A fila de processamento está indisponível. Tente novamente.", 503)

    return jsonify(job=job.to_dict()), 202


@jobs_bp.get("/<job_id>/transcript")
def get_job_transcript(job_id: str):
    """Retorna segmentos corrigidos para a linha do tempo da mídia."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.current_step not in {"merge_complete", "export_complete"}:
        return jsonify(
            error={"message": "A transcrição ainda está sendo preparada."},
            status=job.status,
            progress=job.progress,
        ), 409
    known_segments = job.options.get("known_lyrics_segments") or []
    segment_set = "known_lyrics" if known_segments else "transcript"
    segments = _segments_with_warnings(known_segments or job.transcript_segments or [])
    return jsonify(
        job_id=job.id,
        language=job.detected_language or job.options.get("language"),
        mode=job.options.get("mode", "speech"),
        known_lyrics=job.options.get("known_lyrics", ""),
        known_lyrics_segments=job.options.get("known_lyrics_segments", []),
        transcript_segments=_segments_with_warnings(job.transcript_segments or []),
        segment_set=segment_set,
        segments=segments,
    ), 200


@jobs_bp.patch("/<job_id>/transcript")
def update_job_transcript(job_id: str):
    """Atualiza texto, tempos e quebras de linha sem alterar proveniência ou confiança."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.current_step != "export_complete":
        return _error("Somente transcrições concluídas podem ser editadas.", 409)
    if request.content_length and request.content_length > current_app.config["MAX_TRANSCRIPT_EDIT_BYTES"]:
        return _error("A edição ultrapassa o tamanho máximo permitido.", 413)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("segments"), list):
        return _error("Envie um objeto com a lista 'segments'.", 400)
    segment_set = payload.get("segment_set", "transcript")
    if segment_set not in {"transcript", "known_lyrics"}:
        return _error("'segment_set' inválido.", 400)
    current_segments = (
        job.options.get("known_lyrics_segments") or []
        if segment_set == "known_lyrics" else job.transcript_segments or []
    )
    if segment_set == "known_lyrics" and not current_segments:
        return _error("Este job não tem letra alinhada para editar.", 409)
    if len(current_segments) > current_app.config["MAX_EDITABLE_SEGMENTS"]:
        return _error("A transcrição excede o limite de segmentos editáveis.", 413)
    if len(payload["segments"]) != len(current_segments):
        return _error("A edição deve manter todos os segmentos existentes.", 400)

    originals = {str(segment.get("id")): segment for segment in current_segments}
    edited = []
    seen = set()
    duration_ms = round(job.media_duration_seconds * 1000)
    for item in payload["segments"]:
        if not isinstance(item, dict):
            return _error("Cada segmento deve ser um objeto.", 400)
        segment_id = str(item.get("id", ""))
        original = originals.get(segment_id)
        if original is None or segment_id in seen:
            return _error("A lista contém um identificador desconhecido ou repetido.", 400)
        seen.add(segment_id)
        text = item.get("text")
        start_ms, end_ms = item.get("start_ms"), item.get("end_ms")
        if not isinstance(text, str) or len(text) > 10_000:
            return _error("O texto deve ser uma string de até 10.000 caracteres.", 400)
        if (not isinstance(start_ms, int) or isinstance(start_ms, bool)
                or not isinstance(end_ms, int) or isinstance(end_ms, bool)
                or start_ms < 0 or end_ms <= start_ms or end_ms > duration_ms):
            return _error("Os timestamps devem estar dentro da duração da mídia e início < fim.", 400)
        if "line_break" in item and not isinstance(item["line_break"], bool):
            return _error("'line_break' deve ser booleano.", 400)
        edited.append({
            **original,
            "text": text.strip(),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "line_break": item.get("line_break", original.get("line_break", False)),
            "source": "edit" if text.strip() != str(original.get("text", "")).strip()
                or start_ms != original.get("start_ms") or end_ms != original.get("end_ms")
                or item.get("line_break", original.get("line_break", False)) != original.get("line_break", False)
                else original.get("source", "asr"),
        })
    edited.sort(key=lambda segment: (segment["start_ms"], segment["end_ms"]))
    if segment_set == "known_lyrics":
        job.options = {**job.options, "known_lyrics_segments": edited}
    else:
        job.transcript_segments = edited
    db.session.commit()
    return jsonify(segments=_segments_with_warnings(edited), segment_set=segment_set), 200


@jobs_bp.delete("/<job_id>")
def delete_job_route(job_id: str):
    """Remove job e arquivos associados, se o worker não estiver processando."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.status not in {"completed", "failed"}:
        return _error("Somente jobs concluídos ou falhos podem ser apagados.", 409)
    upload_root = os.path.abspath(current_app.config["UPLOAD_DIR"])
    try:
        cleanup_job_directory(job.id, job.media_path, upload_root, keep_source=False)
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Falha ao apagar arquivos do job %s", job_id)
        return _error("Não foi possível apagar os arquivos associados ao job.", 409)
    delete_job(job)
    return "", 204


def _segments_with_warnings(segments: list[dict]) -> list[dict]:
    """Anexa motivos de revisão sem substituir os valores de confiança originais."""
    result = []
    previous_text = None
    for segment in segments:
        item = dict(segment)
        flags = list(item.get("uncertainty_flags") or [])
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)) and confidence < 0.5:
            flags.append("low_confidence")
        if item.get("avg_logprob") is not None and item["avg_logprob"] < -1.0:
            flags.append("low_confidence")
        if item.get("alignment_status") in {"failed", "uncertain", "unaligned"}:
            flags.append("alignment_uncertain")
        normalized = "".join(char for char in str(item.get("text", "")).casefold() if char.isalnum())
        if normalized and normalized == previous_text:
            flags.append("possible_duplicate")
        item["uncertainty_flags"] = sorted(set(flags))
        item.setdefault("line_break", False)
        item.setdefault("confidence", None)
        item.setdefault("source", "asr")
        item.setdefault("alignment_status", "unknown")
        previous_text = normalized or previous_text
        result.append(item)
    return result


@jobs_bp.get("/<job_id>/export")
def export_job_transcript(job_id: str):
    """Baixa a transcrição como TXT, SRT ou LRC."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.current_step != "export_complete":
        return _error("A transcrição ainda não está pronta para exportação.", 409)

    output_format = request.args.get("format", "srt").strip().lower()
    if output_format == "srt":
        content = render_srt(job.transcript_segments or [])
    elif output_format == "txt":
        content = render_txt(job.transcript_segments or [])
    elif output_format == "lrc":
        segments = job.options.get("known_lyrics_segments") or job.transcript_segments or []
        content = render_lrc(segments, title=Path(job.original_filename).stem)
    else:
        return _error("Formato de exportação não suportado.", 400)

    basename = Path(job.original_filename).stem or "transcricao"
    return send_file(
        BytesIO(content.encode("utf-8")),
        mimetype="text/plain; charset=utf-8",
        as_attachment=True,
        download_name=f"{basename}.{output_format}",
    )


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
    active_jobs = Job.query.filter(Job.status.in_(["queued", "processing"])).count()
    if active_jobs >= current_app.config["MAX_ACTIVE_JOBS"]:
        return _error("O limite de jobs ativos foi atingido. Tente novamente mais tarde.", 429)

    mode = request.form.get("mode", "speech").strip().lower()
    backend = request.form.get("asr_backend", "whisper").strip().lower()
    output_format = request.form.get("output_format", "srt").strip().lower()
    language = request.form.get("language", "auto").strip().lower()
    if mode not in ALLOWED_MODES:
        return _error("Modo não suportado.", 400)
    if backend not in ALLOWED_BACKENDS:
        return _error("Backend ASR não suportado nesta versão.", 400)
    if output_format not in ALLOWED_OUTPUTS:
        return _error("Formato de saída não suportado nesta versão.", 400)
    if not re.fullmatch(r"(?:auto|[a-z]{2,3})", language):
        return _error("Idioma inválido.", 400)
    separate_vocals = request.form.get("separate_vocals", "").lower() in {"1", "true", "on", "yes"}
    known_lyrics = request.form.get("known_lyrics", "").strip()
    if len(known_lyrics) > 50_000:
        return _error("A letra informada ultrapassa 50.000 caracteres.", 400)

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

        options = {
            "mode": mode,
            "asr_backend": backend,
            "language": language,
            "output_format": output_format,
            "separate_vocals": separate_vocals,
            "known_lyrics": known_lyrics,
        }
        media = {
            "original_filename": original_filename[:255],
            "media_path": media_path,
            "media_size_bytes": media_size,
            "media_duration_seconds": probe["duration_seconds"],
            "media_format": probe["format"],
            "has_video": probe["has_video"],
            "audio_stream_index": probe["audio_stream_index"],
            "audio_offset_seconds": probe["audio_offset_seconds"],
        }
        job = create_job(options, job_id=job_id, media=media)
        try:
            enqueue_audio_preparation(job.id)
        except Exception:
            delete_job(job)
            _remove_job_files(job_dir)
            current_app.logger.exception("Não foi possível publicar o job na fila Redis")
            return _error("A fila de processamento está indisponível. Tente novamente.", 503)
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
