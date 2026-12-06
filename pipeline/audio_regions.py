"""Recorta intervalos de um WAV e conserva o mapa para restaurar timestamps."""

import os
import wave
from pathlib import Path


def trim_audio_intervals(
    audio_path: str,
    output_path: str,
    intervals: list[dict],
    *,
    padding_seconds: float = 0.0,
) -> dict:
    """Mantém regiões indicadas em segundos e retorna o mapa saída → origem."""
    if padding_seconds < 0:
        raise ValueError("O padding deve ser não negativo")
    try:
        with wave.open(audio_path, "rb") as source:
            channels = source.getnchannels()
            sample_width = source.getsampwidth()
            sample_rate = source.getframerate()
            frame_count = source.getnframes()
            if channels != 1 or sample_width != 2 or source.getcomptype() != "NONE":
                raise ValueError("O recorte exige WAV PCM mono de 16 bits")
            pad_frames = round(padding_seconds * sample_rate)
            regions = []
            for interval in intervals:
                start_frame = max(0, round(float(interval["start"]) * sample_rate) - pad_frames)
                end_frame = min(frame_count, round(float(interval["end"]) * sample_rate) + pad_frames)
                if end_frame <= start_frame:
                    continue
                if regions and start_frame <= regions[-1][1]:
                    regions[-1] = (regions[-1][0], max(regions[-1][1], end_frame))
                else:
                    regions.append((start_frame, end_frame))

            time_map = []
            output_frame = 0
            with wave.open(audio_path, "rb") as input_audio, wave.open(output_path, "wb") as output_audio:
                output_audio.setnchannels(channels)
                output_audio.setsampwidth(sample_width)
                output_audio.setframerate(sample_rate)
                for start_frame, end_frame in regions:
                    input_audio.setpos(start_frame)
                    frames = input_audio.readframes(end_frame - start_frame)
                    actual_frames = len(frames) // (channels * sample_width)
                    if actual_frames <= 0:
                        continue
                    output_audio.writeframes(frames)
                    time_map.append({
                        "output_start_ms": round(output_frame * 1000 / sample_rate),
                        "output_end_ms": round((output_frame + actual_frames) * 1000 / sample_rate),
                        "source_start_ms": round(start_frame * 1000 / sample_rate),
                        "source_end_ms": round((start_frame + actual_frames) * 1000 / sample_rate),
                    })
                    output_frame += actual_frames
    except (OSError, wave.Error, EOFError, KeyError, TypeError) as exc:
        raise RuntimeError("Não foi possível recortar as regiões do áudio") from exc

    if not time_map or not os.path.isfile(output_path) or os.path.getsize(output_path) <= 44:
        return {"path": audio_path, "time_map": [], "speech_regions": 0, "trimmed": False}
    return {"path": output_path, "time_map": time_map, "speech_regions": len(time_map), "trimmed": True}
