"""Detecta fala com Silero VAD e compacta o áudio preservando mapa temporal."""

import os
import subprocess
import wave
from functools import lru_cache
from pathlib import Path


VAD_SAMPLE_RATE = 16_000


class VoiceActivityError(RuntimeError):
    """Falha ao detectar ou recortar atividade de fala."""


def map_compact_time(time_ms: int, time_map: list[dict], *, is_end: bool) -> int | None:
    """Mapeia um timestamp do áudio compacto para o áudio anterior aos cortes."""
    for region in time_map:
        start = region["output_start_ms"]
        end = region["output_end_ms"]
        contains_time = start < time_ms <= end if is_end else start <= time_ms < end
        if contains_time:
            return region["source_start_ms"] + time_ms - start
    if time_map and time_ms == time_map[-1]["output_end_ms"]:
        return time_map[-1]["source_end_ms"]
    return None


def map_source_time(time_ms: int, time_map: list[dict], *, is_end: bool) -> int | None:
    """Mapeia um timestamp do áudio original para o áudio compacto."""
    for index, region in enumerate(time_map):
        source_start = region["source_start_ms"]
        source_end = region["source_end_ms"]
        contains_time = source_start < time_ms <= source_end if is_end else source_start <= time_ms < source_end
        if contains_time:
            return region["output_start_ms"] + time_ms - source_start
        if time_ms < source_start:
            return region["output_start_ms"]
        if is_end and index + 1 < len(time_map) and time_ms < time_map[index + 1]["source_start_ms"]:
            return region["output_end_ms"]
    if time_map:
        return time_map[-1]["output_end_ms"]
    return None


@lru_cache(maxsize=1)
def _load_vad_model():
    try:
        from silero_vad import load_silero_vad
    except ImportError as exc:
        raise VoiceActivityError("Silero VAD não está instalado") from exc
    return load_silero_vad()


def trim_silence(
    audio_path: str,
    output_dir: str,
    *,
    padding_seconds: float = 0.5,
    threshold: float = 0.5,
    min_speech_duration_ms: int = 250,
    min_silence_duration_ms: int = 500,
) -> dict:
    """Compacta o áudio em regiões de fala + padding e retorna mapa de tempos.

    O mapa relaciona o intervalo compacto à posição correspondente no WAV de
    entrada, para que a junção restaure os timestamps no arquivo original.
    Se nenhuma fala for detectada, mantém o áudio inteiro para evitar zerar o job.
    """
    if padding_seconds < 0:
        raise ValueError("O padding do VAD deve ser não negativo")
    vad_audio_path = str(Path(output_dir) / "vad-analysis-16khz.wav")
    trimmed_path = str(Path(output_dir) / "audio-vad-trimmed.wav")
    _make_vad_copy(audio_path, vad_audio_path)

    speech_intervals = _detect_speech_regions(
        vad_audio_path,
        threshold=threshold,
        min_speech_duration_ms=min_speech_duration_ms,
        min_silence_duration_ms=min_silence_duration_ms,
    )

    if not speech_intervals:
        return {"path": audio_path, "time_map": [], "speech_regions": 0, "trimmed": False}

    try:
        with wave.open(audio_path, "rb") as audio:
            channels = audio.getnchannels()
            sample_width = audio.getsampwidth()
            sample_rate = audio.getframerate()
            frame_count = audio.getnframes()
            if channels != 1 or sample_width != 2 or audio.getcomptype() != "NONE":
                raise VoiceActivityError("O VAD exige WAV PCM mono de 16 bits")
            padding_frames = round(padding_seconds * sample_rate)
            regions = []
            for interval in speech_intervals:
                start_frame = max(0, round(interval["start"] * sample_rate / VAD_SAMPLE_RATE) - padding_frames)
                end_frame = min(frame_count, round(interval["end"] * sample_rate / VAD_SAMPLE_RATE) + padding_frames)
                if regions and start_frame <= regions[-1][1]:
                    regions[-1] = (regions[-1][0], max(regions[-1][1], end_frame))
                else:
                    regions.append((start_frame, end_frame))

            time_map = []
            output_frame = 0
            with wave.open(audio_path, "rb") as input_audio, wave.open(trimmed_path, "wb") as output_audio:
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
    except VoiceActivityError:
        raise
    except (OSError, wave.Error, EOFError) as exc:
        raise VoiceActivityError("Não foi possível recortar as regiões de fala") from exc

    if not time_map or not os.path.isfile(trimmed_path) or os.path.getsize(trimmed_path) <= 44:
        return {"path": audio_path, "time_map": [], "speech_regions": 0, "trimmed": False}
    return {"path": trimmed_path, "time_map": time_map, "speech_regions": len(time_map), "trimmed": True}


def _detect_speech_regions(
    vad_audio_path: str,
    *,
    threshold: float,
    min_speech_duration_ms: int,
    min_silence_duration_ms: int,
) -> list[dict]:
    """Analisa janelas com overlap para limitar o uso de memória em mídias longas."""
    try:
        import torch
        from silero_vad import get_speech_timestamps

        model = _load_vad_model()
        intervals = []
        with wave.open(vad_audio_path, "rb") as vad_audio:
            sample_rate = vad_audio.getframerate()
            frame_count = vad_audio.getnframes()
            window_frames = 60 * sample_rate
            overlap_frames = sample_rate
            stride_frames = window_frames - 2 * overlap_frames
            start_frame = 0
            while start_frame < frame_count:
                end_frame = min(frame_count, start_frame + window_frames)
                vad_audio.setpos(start_frame)
                samples = vad_audio.readframes(end_frame - start_frame)
                audio_tensor = torch.frombuffer(bytearray(samples), dtype=torch.int16).to(torch.float32) / 32768.0
                local_intervals = get_speech_timestamps(
                    audio_tensor,
                    model,
                    threshold=threshold,
                    sampling_rate=sample_rate,
                    min_speech_duration_ms=min_speech_duration_ms,
                    min_silence_duration_ms=min_silence_duration_ms,
                    speech_pad_ms=0,
                    return_seconds=False,
                )
                for interval in local_intervals:
                    absolute_start = start_frame + interval["start"]
                    absolute_end = start_frame + interval["end"]
                    if intervals and absolute_start <= intervals[-1]["end"]:
                        intervals[-1]["end"] = max(intervals[-1]["end"], absolute_end)
                    else:
                        intervals.append({"start": absolute_start, "end": absolute_end})
                if end_frame == frame_count:
                    break
                start_frame += stride_frames
        return intervals
    except VoiceActivityError:
        raise
    except Exception as exc:
        raise VoiceActivityError("Silero VAD falhou ao analisar o áudio") from exc


def _make_vad_copy(audio_path: str, vad_audio_path: str) -> None:
    """Reamostra apenas a cópia de análise para a taxa aceita pelo VAD."""
    try:
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-i", audio_path, "-ac", "1", "-ar", str(VAD_SAMPLE_RATE),
                "-c:a", "pcm_s16le", "-f", "wav", vad_audio_path,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        raise VoiceActivityError("Não foi possível preparar o áudio para o VAD") from exc
