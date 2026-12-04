"""Extração de uma faixa de áudio para PCM normalizado."""

import os
import subprocess

from pipeline.media_probe import MediaProbeError, probe_media


SAMPLE_RATE = 16_000
CHANNELS = 1


class AudioExtractionError(RuntimeError):
    """FFmpeg não conseguiu produzir um áudio utilizável."""


class AudioExtractorUnavailable(RuntimeError):
    """FFmpeg não está instalado ou não pode ser executado."""


def extract_audio(
    media_path: str,
    output_path: str,
    audio_stream_index: int,
    *,
    timeout_seconds: int = 1800,
) -> dict:
    """Extrai a faixa escolhida para WAV PCM mono a 16 kHz."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                media_path,
                "-map",
                f"0:{audio_stream_index}",
                "-vn",
                "-sn",
                "-dn",
                "-map_metadata",
                "-1",
                "-af",
                "asetpts=PTS-STARTPTS",
                "-ac",
                str(CHANNELS),
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                output_path,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except FileNotFoundError as exc:
        raise AudioExtractorUnavailable("FFmpeg não está instalado") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioExtractionError("A extração do áudio excedeu o tempo limite") from exc

    if result.returncode != 0:
        raise AudioExtractionError("FFmpeg não conseguiu extrair a faixa de áudio")
    if not os.path.isfile(output_path) or os.path.getsize(output_path) <= 44:
        raise AudioExtractionError("FFmpeg não produziu um arquivo de áudio válido")

    try:
        audio_info = probe_media(output_path, ".wav")
    except MediaProbeError as exc:
        raise AudioExtractionError("O áudio extraído não passou na validação") from exc

    return {
        "path": output_path,
        "duration_seconds": audio_info["duration_seconds"],
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
    }
