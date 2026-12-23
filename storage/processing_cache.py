"""Identificação de uploads e chave de compatibilidade do processamento."""

import hashlib
import json
import secrets
from pathlib import Path

from werkzeug.utils import secure_filename


# Bump this if pipeline behavior changes without a corresponding option or model change.
PROCESSING_CACHE_VERSION = 4


def create_upload_directory_name(filename: str, job_id: str) -> str:
    """Combina nome seguro do arquivo com um sufixo aleatório por envio."""
    safe_name = secure_filename(Path(filename).name) or "media"
    safe_name = safe_name[:180].rstrip("._-") or "media"
    return f"{safe_name}-{secrets.token_hex(8)}-{job_id}"


def build_processing_cache_key(media_path: str, options: dict, config) -> str:
    """Hash do conteúdo e de todas as opções que alteram o resultado da transcrição."""
    content_hash = hashlib.sha256()
    with open(media_path, "rb") as media_file:
        for block in iter(lambda: media_file.read(1024 * 1024), b""):
            content_hash.update(block)

    mode = options.get("mode", "speech")
    backend = options.get("asr_backend", "whisper")
    uses_speech_vad = options.get("use_vad", True) and mode not in {"music", "sync"}
    uses_demucs = mode == "music" and options.get("separate_vocals", False)
    uses_music_vad = uses_demucs
    processing = {
        "version": PROCESSING_CACHE_VERSION,
        "options": {
            "mode": mode,
            "asr_backend": backend,
            "qwen_model": options.get("qwen_model", "1.7b") if backend == "qwen3" else None,
            "whisper_model": options.get("whisper_model", config.get("WHISPER_MODEL", "large")) if backend == "whisper" else None,
            "language": options.get("language", "auto"),
            "sample_rate_mode": options.get("sample_rate_mode", "16khz"),
            "use_vad": uses_speech_vad,
            "chunk_seconds": options.get("chunk_seconds", config.get("AUDIO_CHUNK_SECONDS", 45)),
            "chunk_overlap_seconds": config.get("AUDIO_CHUNK_OVERLAP_SECONDS", 2),
            "reprocess_at_end": options.get("reprocess_at_end", False),
            "auto_select_chunks": options.get("auto_select_chunks", False),
            "separate_vocals": uses_demucs,
            "known_lyrics": options.get("known_lyrics", ""),
        },
        "models": {
            "whisper": options.get("whisper_model", config.get("WHISPER_MODEL", "large")) if backend == "whisper" else None,
            "whisper_compute_type": config.get("WHISPER_COMPUTE_TYPE", "int8") if backend == "whisper" else None,
            "whisper_beam_size": config.get("WHISPER_BEAM_SIZE", 5) if backend == "whisper" else None,
            "whisper_device": config.get("WHISPER_DEVICE", "cpu") if backend == "whisper" else None,
            "qwen": (
                config.get("QWEN3_MODEL_0_6B" if options.get("qwen_model") == "0.6b" else "QWEN3_MODEL_1_7B", "")
                if backend == "qwen3" else None
            ),
            "qwen_aligner": config.get("QWEN3_ALIGNER_MODEL") if backend == "qwen3" and options.get("known_lyrics") else None,
            "qwen_device": config.get("QWEN3_DEVICE", "cpu") if backend == "qwen3" else None,
            "qwen_dtype": config.get("QWEN3_DTYPE", "bfloat16") if backend == "qwen3" else None,
            "qwen_max_batch": config.get("QWEN3_MAX_INFERENCE_BATCH_SIZE", 1) if backend == "qwen3" else None,
            "qwen_max_new_tokens": config.get("QWEN3_MAX_NEW_TOKENS", 512) if backend == "qwen3" else None,
            "demucs": config.get("DEMUCS_MODEL", "htdemucs") if uses_demucs else None,
            "demucs_device": config.get("DEMUCS_DEVICE", "cpu") if uses_demucs else None,
            "speech_vad": {
                "threshold": config.get("SILERO_VAD_THRESHOLD", 0.5),
                "padding_seconds": config.get("SILERO_VAD_PADDING_SECONDS", 0.5),
                "min_speech_ms": config.get("SILERO_VAD_MIN_SPEECH_MS", 250),
                "min_silence_ms": config.get("SILERO_VAD_MIN_SILENCE_MS", 500),
            } if uses_speech_vad else None,
            "music_vad": {
                "threshold": config.get("MUSIC_VAD_THRESHOLD", 0.5),
                "padding_seconds": config.get("MUSIC_VAD_PADDING_SECONDS", 1),
            } if uses_music_vad else None,
        },
    }
    signature = json.dumps(processing, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256()
    digest.update(content_hash.digest())
    digest.update(signature.encode("utf-8"))
    return digest.hexdigest()
