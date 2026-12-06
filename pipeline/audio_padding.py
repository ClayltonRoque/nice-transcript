"""Adiciona silêncio controlado às extremidades do áudio de inferência."""

import wave
from pathlib import Path


def add_edge_silence(audio_path: str, output_dir: str, *, seconds: float = 1.0) -> str:
    """Escreve um WAV com silêncio antes e depois, preservando o áudio original."""
    if seconds < 0:
        raise ValueError("A duração do silêncio deve ser não negativa")

    output_path = str(Path(output_dir) / "audio-edge-padded.wav")
    try:
        with wave.open(audio_path, "rb") as source:
            channels = source.getnchannels()
            sample_width = source.getsampwidth()
            sample_rate = source.getframerate()
            if source.getcomptype() != "NONE" or sample_rate <= 0:
                raise ValueError("O áudio precisa ser WAV PCM com taxa válida")
            silence_frames = round(seconds * sample_rate)
            silence = b"\0" * silence_frames * channels * sample_width
            with wave.open(output_path, "wb") as target:
                target.setnchannels(channels)
                target.setsampwidth(sample_width)
                target.setframerate(sample_rate)
                target.writeframes(silence)
                while True:
                    frames = source.readframes(65_536)
                    if not frames:
                        break
                    target.writeframes(frames)
                target.writeframes(silence)
    except (OSError, wave.Error) as exc:
        raise RuntimeError("Não foi possível adicionar silêncio às extremidades do áudio") from exc
    return output_path
