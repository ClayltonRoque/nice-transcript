"""Rotas de criação de jobs de transcrição."""

import os
import re
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request, send_file
from werkzeug.utils import secure_filename

from app.jobs.repository import (
    clear_job_artifact_metadata,
    create_job,
    create_reprocess_job,
    delete_job,
    find_completed_cached_job,
    get_job,
    reset_failed_job_for_retry,
    save_chunk_selection,
    set_job_status,
)
from pipeline.media_probe import (
    EXTENSION_FORMATS,
    MediaProbeError,
    MediaProbeUnavailable,
    probe_media,
)
from workers.queue import enqueue_audio_preparation, enqueue_chunk_transcription, enqueue_reprocess
from pipeline.export_transcript import render_lrc, render_srt, render_txt
from storage.cleanup import cleanup_job_directory
from storage.processing_cache import build_processing_cache_key, create_upload_directory_name


jobs_bp = Blueprint("jobs", __name__, url_prefix="/api/jobs")
ALLOWED_MODES = {"speech", "music", "sync", "auto"}
ALLOWED_BACKENDS = {"whisper", "qwen3"}
ALLOWED_WHISPER_MODELS = {"tiny", "small", "medium", "turbo", "large"}
ALLOWED_OUTPUTS = {"txt", "srt", "lrc"}
ALLOWED_REPROCESS_BACKENDS = {"whisper", "qwen3"}


def _error(message: str, status: int):
    return jsonify(error={"message": message}), status


def _can_reuse_prepared_audio(job) -> bool:
    """Verifica se um retry pode pular a extração, VAD/Demucs e chunking."""
    inference_path = (job.options or {}).get("inference_audio_path")
    if not inference_path or not Path(inference_path).is_file():
        return False
    if not job.audio_path or not Path(job.audio_path).is_file():
        return False
    chunks = job.chunks or []
    return bool(chunks) and all(
        chunk.get("path") and Path(chunk["path"]).is_file()
        for chunk in chunks
    ) and bool((job.options or {}).get("chunk_selection"))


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


@jobs_bp.get("/<job_id>/chunks")
def get_job_chunks(job_id: str):
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.current_step != "chunks_ready":
        return _error("Os chunks ainda não estão disponíveis para revisão.", 409)
    return jsonify(chunks=[{
        "index": chunk["index"], "start_ms": chunk["start_ms"],
        "end_ms": chunk["end_ms"], "duration_ms": chunk["duration_ms"],
        "audio_url": f"/api/jobs/{job.id}/chunks/{chunk['index']}/audio",
    } for chunk in job.chunks or []]), 200


@jobs_bp.get("/<job_id>/chunks/<int:index>/audio")
def get_job_chunk_audio(job_id: str, index: int):
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    chunk = next((item for item in job.chunks or [] if item.get("index") == index), None)
    if chunk is None:
        return _error("Chunk não encontrado.", 404)
    root = Path(job.media_path).parent.resolve()
    path = Path(chunk.get("path", "")).resolve()
    if root not in path.parents or not path.is_file():
        return _error("Áudio do chunk não está disponível.", 404)
    return send_file(path, mimetype="audio/wav", conditional=True)


@jobs_bp.post("/<job_id>/chunks/selection")
def select_job_chunks(job_id: str):
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.status != "queued" or job.current_step != "chunks_ready":
        return _error("A seleção só pode ser alterada antes da transcrição.", 409)
    body = request.get_json(silent=True) or {}
    submitted = body.get("chunks")
    if not isinstance(submitted, list) or not submitted:
        return _error("Selecione pelo menos um chunk.", 400)
    known = {int(chunk["index"]): chunk for chunk in job.chunks or []}
    selection, seen = [], set()
    try:
        for item in submitted:
            index, start, end = int(item["index"]), int(item["start_ms"]), int(item["end_ms"])
            chunk = known.get(index)
            if chunk is None or index in seen or start < 0 or end <= start or end > int(chunk["duration_ms"]):
                raise ValueError
            seen.add(index)
            selection.append({"index": index, "start_ms": start, "end_ms": end})
    except (TypeError, ValueError, KeyError):
        return _error("A seleção contém índices ou intervalos de tempo inválidos.", 400)
    if job.options.get("mode") == "sync" and (
        seen != set(known)
        or any(
            item["start_ms"] != 0
            or item["end_ms"] != int(known[item["index"]]["duration_ms"])
            for item in selection
        )
    ):
        return _error(
            "A sincronização exige todos os chunks inteiros para manter os tempos corretos.",
            400,
        )
    save_chunk_selection(job, selection)
    set_job_status(job, "queued", current_step="transcription_queued", progress=40)
    try:
        enqueue_chunk_transcription(job.id)
    except Exception:
        set_job_status(job, "queued", current_step="chunks_ready", progress=40)
        current_app.logger.exception("Não foi possível enfileirar a transcrição dos chunks %s", job_id)
        return _error("A fila de processamento está indisponível. Tente novamente.", 503)
    return jsonify(job=job.to_dict()), 202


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

    reuse_preparation = _can_reuse_prepared_audio(job)
    try:
        if not reuse_preparation:
            cleanup_job_directory(
                job.id,
                job.media_path,
                os.path.abspath(current_app.config["UPLOAD_DIR"]),
                keep_source=True,
            )
            clear_job_artifact_metadata(job, keep_source=True, clear_transcript=True)
        reset_failed_job_for_retry(
            job,
            max_retries,
            preserve_preparation=reuse_preparation,
        )
        if reuse_preparation:
            set_job_status(job, "queued", current_step="transcription_queued", progress=40)
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Não foi possível preparar o retry do job %s", job_id)
        return _error(str(exc), 409)

    try:
        if reuse_preparation:
            enqueue_chunk_transcription(job.id)
        else:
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
    if job.current_step not in {"merge_complete", "export_complete", "reprocess_complete"}:
        return jsonify(
            error={"message": "A transcrição ainda está sendo preparada."},
            status=job.status,
            progress=job.progress,
        ), 409
    return jsonify(
        job_id=job.id,
        language=job.detected_language or job.options.get("language"),
        mode=job.options.get("mode", "speech"),
        known_lyrics=job.options.get("known_lyrics", ""),
        known_lyrics_segments=job.options.get("known_lyrics_segments", []),
        segments=job.transcript_segments or [],
    ), 200


@jobs_bp.get("/<job_id>/quality")
def get_job_quality(job_id: str):
    """Retorna os indicadores de qualidade da transcrição pronta."""
    job = get_job(job_id)
    if job is None:
        return _error("Job não encontrado.", 404)
    if job.current_step not in {"merge_complete", "export_complete"}:
        return _error("A qualidade só pode ser analisada após a transcrição.", 409)
    segments = job.transcript_segments or []
    counts = {level: sum(segment.get("quality_level") == level for segment in segments) for level in ("good", "attention", "critical", "unknown")}
    return jsonify(job_id=job.id, counts=counts, segments=[{
        "id": segment.get("id"),
        "start_ms": segment.get("start_ms"),
        "end_ms": segment.get("end_ms"),
        "text": segment.get("text", ""),
        "quality_score": segment.get("quality_score"),
        "quality_level": segment.get("quality_level", "unknown"),
        "quality_reasons": segment.get("quality_reasons", []),
        "quality_source": segment.get("quality_source", "unknown"),
    } for segment in segments]), 200


@jobs_bp.post("/<job_id>/reprocess")
def create_reprocess_job_route(job_id: str):
    """Cria um job filho para reprocessar segmentos escolhidos pelo usuário."""
    parent = get_job(job_id)
    if parent is None:
        return _error("Job não encontrado.", 404)
    if parent.current_step not in {"merge_complete", "export_complete"}:
        return _error("O reprocessamento só pode ser iniciado após a transcrição.", 409)
    body = request.get_json(silent=True) or {}
    raw_ids = body.get("segment_ids")
    if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 20:
        return _error("Selecione entre 1 e 20 segmentos para reprocessar.", 400)
    try:
        segment_ids = list(dict.fromkeys(int(value) for value in raw_ids))
    except (TypeError, ValueError):
        return _error("A seleção de segmentos é inválida.", 400)
    known = {int(segment["id"]): segment for segment in parent.transcript_segments or []}
    if any(segment_id not in known for segment_id in segment_ids):
        return _error("A seleção contém um segmento inexistente.", 400)
    total_duration = sum(
        max(0, int(known[segment_id]["end_ms"]) - int(known[segment_id]["start_ms"]))
        for segment_id in segment_ids
    )
    if total_duration > 10 * 60 * 1000:
        return _error("A duração total selecionada ultrapassa 10 minutos.", 400)

    backend = str(body.get("backend", parent.options.get("asr_backend", "whisper"))).strip().lower()
    if backend not in ALLOWED_REPROCESS_BACKENDS:
        return _error("Backend ASR inválido para reprocessamento.", 400)
    whisper_model = str(body.get("whisper_model", parent.options.get("whisper_model", current_app.config.get("WHISPER_MODEL", "large")))).strip().lower()
    qwen_model = str(body.get("qwen_model", parent.options.get("qwen_model", "1.7b"))).strip().lower()
    if whisper_model not in ALLOWED_WHISPER_MODELS or qwen_model not in {"0.6b", "1.7b"}:
        return _error("Modelo ASR inválido para reprocessamento.", 400)
    try:
        context_ms = int(body.get("context_ms", 1500))
    except (TypeError, ValueError):
        return _error("O contexto do reprocessamento é inválido.", 400)
    if not 500 <= context_ms <= 3000:
        return _error("O contexto deve ficar entre 0,5 e 3 segundos.", 400)

    child_id = str(uuid4())
    options = {
        "reprocess_parent_id": parent.id,
        "reprocess_segment_ids": segment_ids,
        "reprocess_context_ms": context_ms,
        "asr_backend": backend,
        "whisper_model": whisper_model,
        "qwen_model": qwen_model,
        "language": parent.options.get("language", "auto"),
    }
    review_job = create_reprocess_job(parent, job_id=child_id, options=options)
    try:
        enqueue_reprocess(review_job.id)
    except Exception:
        delete_job(review_job)
        current_app.logger.exception("Não foi possível enfileirar o reprocessamento %s", review_job.id)
        return _error("A fila de processamento está indisponível. Tente novamente.", 503)
    return jsonify(job=review_job.to_dict()), 202


@jobs_bp.post("/<job_id>/reprocess/accept")
def accept_reprocess_job(job_id: str):
    """Aceita alternativas selecionadas de um job filho."""
    parent = get_job(job_id)
    if parent is None:
        return _error("Job original não encontrado.", 404)
    body = request.get_json(silent=True) or {}
    review_job = get_job(str(body.get("reprocess_job_id", "")))
    if review_job is None or review_job.options.get("reprocess_parent_id") != parent.id:
        return _error("Reprocessamento não encontrado para este job.", 404)
    if review_job.status != "completed" or review_job.current_step != "reprocess_complete":
        return _error("O reprocessamento ainda não está pronto para aceite.", 409)
    accepted_ids = {str(value) for value in body.get("candidate_ids", [])}
    candidates = {
        str(segment.get("id")): segment
        for segment in review_job.transcript_segments or []
        if str(segment.get("id")) in accepted_ids
    }
    if not candidates:
        return _error("Selecione pelo menos uma alternativa.", 400)
    original = parent.transcript_segments or []
    history = list(parent.options.get("transcript_revisions", []))
    if not history:
        history.append({
            "revision_id": str(uuid4()),
            "type": "original",
            "segments": original,
        })
    replacement_by_source = {}
    for candidate in candidates.values():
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
    history.append({
        "revision_id": str(uuid4()),
        "type": "snapshot",
        "job_id": review_job.id,
        "segments": original,
    })
    parent.options = {**parent.options, "transcript_revisions": history[-5:]}
    parent.transcript_segments = sorted(revised, key=lambda segment: (segment["start_ms"], segment["end_ms"]))
    for index, segment in enumerate(parent.transcript_segments, start=1):
        segment["id"] = index
    from app.extensions import db

    db.session.commit()
    return jsonify(job=parent.to_dict()), 200


@jobs_bp.post("/<job_id>/reprocess/restore")
def restore_transcript_revision(job_id: str):
    """Restaura uma versão anterior salva antes de aceitar alternativas."""
    parent = get_job(job_id)
    if parent is None:
        return _error("Job original não encontrado.", 404)
    if parent.current_step not in {"merge_complete", "export_complete"}:
        return _error("A transcrição ainda não pode ser restaurada.", 409)
    body = request.get_json(silent=True) or {}
    revision_id = str(body.get("revision_id", ""))
    revisions = parent.options.get("transcript_revisions", [])
    revision = next(
        (item for item in revisions if str(item.get("revision_id")) == revision_id),
        None,
    )
    if revision is None or not isinstance(revision.get("segments"), list):
        return _error("Versão da transcrição não encontrada.", 404)

    from app.extensions import db

    current = parent.transcript_segments or []
    revisions = [*revisions, {
        "revision_id": str(uuid4()),
        "type": "snapshot",
        "segments": current,
    }]
    parent.options = {**parent.options, "transcript_revisions": revisions[-5:]}
    parent.transcript_segments = revision["segments"]
    db.session.commit()
    return jsonify(job=parent.to_dict()), 200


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
    if len(original_filename) > 255:
        suffix = Path(original_filename).suffix
        original_filename = f"{Path(original_filename).stem[:255 - len(suffix)]}{suffix}"

    mode = request.form.get("mode", "speech").strip().lower()
    backend = request.form.get("asr_backend", "whisper").strip().lower()
    submission_path = request.form.get("submission_path", "custom").strip().lower()
    qwen_model = request.form.get("qwen_model", "1.7b").strip().lower()
    whisper_model = request.form.get(
        "whisper_model", current_app.config.get("WHISPER_MODEL", "large")
    ).strip().lower()
    direct_submission = submission_path == "direct"
    output_format = (
        "srt" if direct_submission
        else request.form.get("output_format", "srt").strip().lower()
    )
    language = (
        "auto" if direct_submission
        else request.form.get("language", "auto").strip().lower()
    )
    sample_rate_mode = (
        "16khz" if direct_submission
        else request.form.get("sample_rate_mode", "16khz").strip().lower()
    )
    use_recommended_value = request.form.get("use_recommended", "true").strip().lower()
    if use_recommended_value not in {"0", "1", "false", "true", "no", "yes", "off", "on"}:
        return _error("Opção de configuração recomendada inválida.", 400)
    use_recommended = use_recommended_value in {"1", "true", "yes", "on"}
    use_vad_value = (
        str(use_recommended and mode == "speech").lower() if direct_submission
        else request.form.get("use_vad", "true").strip().lower()
    )
    if use_vad_value not in {"0", "1", "false", "true", "no", "yes", "off", "on"}:
        return _error("Opção de detecção de fala inválida.", 400)
    use_vad = use_vad_value in {"1", "true", "yes", "on"}
    auto_select_chunks = direct_submission or request.form.get(
        "auto_select_chunks", ""
    ).lower() in {"1", "true", "on", "yes"}
    reprocess_at_end = not direct_submission and request.form.get(
        "reprocess_at_end", ""
    ).lower() in {"1", "true", "on", "yes"}
    chunk_seconds_value = (
        "45" if direct_submission
        else request.form.get("chunk_seconds", "45").strip().lower()
    )
    if chunk_seconds_value == "full":
        chunk_seconds = None
    elif chunk_seconds_value in {"10", "15", "30", "45", "60"}:
        chunk_seconds = int(chunk_seconds_value)
    else:
        return _error("Tamanho de chunk inválido.", 400)
    if mode not in ALLOWED_MODES:
        return _error("Modo não suportado.", 400)
    if submission_path not in {"direct", "custom"}:
        return _error("Caminho de envio inválido.", 400)
    if direct_submission and mode not in {"speech", "music"}:
        return _error("O envio direto está disponível somente para fala e música.", 400)
    if backend not in ALLOWED_BACKENDS:
        return _error("Backend ASR não suportado nesta versão.", 400)
    if mode == "sync" and backend != "qwen3":
        return _error("A sincronização exige o Qwen3 ForcedAligner.", 400)
    if qwen_model not in {"1.7b", "0.6b"}:
        return _error("Modelo Qwen3 não suportado nesta versão.", 400)
    if whisper_model not in ALLOWED_WHISPER_MODELS:
        return _error("Modelo Whisper não suportado nesta versão.", 400)
    if output_format not in ALLOWED_OUTPUTS:
        return _error("Formato de saída não suportado nesta versão.", 400)
    if not re.fullmatch(r"(?:auto|[a-z]{2,3})", language):
        return _error("Idioma inválido.", 400)
    if sample_rate_mode not in {"16khz", "original"}:
        return _error("Taxa de amostragem não suportada.", 400)
    separate_vocals = (
        direct_submission and mode == "music" and use_recommended
    ) or (
        not direct_submission and request.form.get(
            "separate_vocals", ""
        ).lower() in {"1", "true", "on", "yes"}
    )
    known_lyrics = request.form.get("known_lyrics", "").strip()
    if len(known_lyrics) > 50_000:
        return _error("A letra informada ultrapassa 50.000 caracteres.", 400)
    if mode == "sync" and not known_lyrics:
        return _error("Informe o texto que será sincronizado.", 400)
    if mode == "sync":
        use_vad = False
        separate_vocals = False

    job_id = str(uuid4())
    upload_root = os.path.abspath(current_app.config["UPLOAD_DIR"])
    job_dir = os.path.join(upload_root, create_upload_directory_name(original_filename, job_id))
    os.makedirs(job_dir, mode=0o700, exist_ok=False)
    media_path = os.path.join(job_dir, original_filename)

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
        if mode == "sync" and probe["duration_seconds"] > 300:
            raise MediaProbeError(
                "A sincronização com ForcedAlign é limitada a mídias de até 5 minutos"
            )

        options = {
            "mode": mode,
            "asr_backend": backend,
            "qwen_model": qwen_model,
            "whisper_model": whisper_model,
            "language": language,
            "sample_rate_mode": sample_rate_mode,
            "use_vad": use_vad,
            "auto_select_chunks": auto_select_chunks,
            "reprocess_at_end": reprocess_at_end,
            "chunk_seconds": chunk_seconds,
            "output_format": output_format,
            "separate_vocals": separate_vocals,
            "known_lyrics": known_lyrics,
        }
        processing_cache_key = build_processing_cache_key(media_path, options, current_app.config)
        cached_job = (
            find_completed_cached_job(processing_cache_key)
            if auto_select_chunks else None
        )
        if cached_job is not None:
            _remove_job_files(job_dir)
            return jsonify(job=cached_job.to_dict(), cache_hit=True), 200

        media = {
            "processing_cache_key": processing_cache_key,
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
