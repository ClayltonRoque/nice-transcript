"""Inspeção e validação de arquivos de mídia com FFprobe."""

import json
import math
import subprocess


class MediaProbeError(ValueError):
    """Arquivo inválido, não suportado ou sem faixa de áudio legível."""


class MediaProbeUnavailable(RuntimeError):
    """FFprobe não está instalado ou não pode ser executado."""


EXTENSION_FORMATS = {
    ".mp3": {"mp3"},
    ".wav": {"wav"},
    ".m4a": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    ".flac": {"flac"},
    ".ogg": {"ogg"},
    ".mp4": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    ".mov": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    ".mkv": {"matroska"},
    ".webm": {"matroska", "webm"},
}


def probe_media(path: str, extension: str) -> dict:
    """Lê metadados reais do arquivo e exige ao menos uma faixa de áudio."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=format_name,duration,start_time:stream=index,codec_type,duration,start_time,sample_rate",
                "-of", "json", path,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise MediaProbeUnavailable("FFprobe não está instalado") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaProbeError("A inspeção da mídia excedeu o tempo limite") from exc

    if result.returncode != 0:
        raise MediaProbeError("O arquivo não pôde ser lido como mídia válida")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaProbeError("FFprobe retornou metadados inválidos") from exc

    format_info = payload.get("format") or {}
    format_names = set((format_info.get("format_name") or "").split(","))
    expected_formats = EXTENSION_FORMATS.get(extension.lower())
    if not expected_formats or not (format_names & expected_formats):
        raise MediaProbeError("A extensão do arquivo não corresponde ao formato detectado")

    streams = payload.get("streams") or []
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if not audio_streams:
        raise MediaProbeError("O arquivo não contém uma faixa de áudio")

    raw_duration = format_info.get("duration")
    if raw_duration is None:
        raw_duration = audio_streams[0].get("duration")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError) as exc:
        raise MediaProbeError("Não foi possível determinar a duração da mídia") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise MediaProbeError("A duração da mídia é inválida")

    try:
        media_start = float(format_info.get("start_time") or 0)
        audio_start = float(audio_streams[0].get("start_time") or media_start)
    except (TypeError, ValueError):
        media_start = 0.0
        audio_start = media_start

    try:
        sample_rate = int(audio_streams[0]["sample_rate"])
    except (KeyError, TypeError, ValueError):
        sample_rate = None

    return {
        "format": ",".join(sorted(format_names)),
        "duration_seconds": duration,
        "has_video": any(s.get("codec_type") == "video" for s in streams),
        "audio_stream_index": int(audio_streams[0]["index"]),
        "audio_offset_seconds": max(0.0, audio_start - media_start),
        "sample_rate": sample_rate,
    }
