"""Separação opcional de vocais via executável Demucs."""

import os
import subprocess
import sys
from pathlib import Path


def separate_vocals(
    audio_path: str,
    output_dir: str,
    *,
    model: str = "htdemucs",
    device: str = "cpu",
    target_sample_rate: int | None = 16_000,
) -> str:
    """Retorna o stem vocal em WAV; falhas são tratadas pelo worker como fallback."""
    root = Path(output_dir) / "demucs"
    root.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "demucs", "--two-stems=vocals",
        "-n", model, "-d", device, "-o", str(root), audio_path,
    ]
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=7200,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        raise RuntimeError("Demucs não conseguiu separar o stem vocal") from exc
    stems = list(root.glob(f"{model}/**/vocals.wav"))
    if not stems:
        raise RuntimeError("Demucs não produziu o stem vocal esperado")
    normalized = str(Path(output_dir) / "vocals-mono.wav")
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(stems[0]), "-ac", "1",
    ]
    if target_sample_rate is not None:
        command.extend(["-ar", str(target_sample_rate)])
    command.extend(["-c:a", "pcm_s16le", normalized])
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=1800)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        raise RuntimeError("Não foi possível normalizar o stem vocal") from exc
    if not os.path.isfile(normalized) or os.path.getsize(normalized) <= 44:
        raise RuntimeError("Stem vocal normalizado inválido")
    return normalized
