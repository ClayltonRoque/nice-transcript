"""Detecta canto no stem do Demucs e remove silêncio da inferência musical."""

import math
import subprocess
import wave
from functools import lru_cache
from pathlib import Path

from pipeline.audio_regions import trim_audio_intervals


SAMPLE_RATE = 16_000
WINDOW_SECONDS = 3
HOP_SECONDS = 1
FRAME_COUNT = 38
MASK_RATE = 100


class MusicVoiceDetectionError(RuntimeError):
    """Falha ao localizar atividade vocal no áudio musical."""


@lru_cache(maxsize=1)
def _load_detector(device: str):
    try:
        from voicedetect import from_pretrained
    except ImportError as exc:
        raise MusicVoiceDetectionError("elemusic-voicedetect não está instalado") from exc
    try:
        return from_pretrained("elemusic/elemusic-voicedetect-v1", device=device)
    except Exception as exc:
        raise MusicVoiceDetectionError("Não foi possível carregar o detector de canto") from exc


def trim_music_vocals(
    mix_path: str,
    vocal_path: str,
    output_dir: str,
    *,
    threshold: float = 0.5,
    padding_seconds: float = 1.0,
    device: str = "cpu",
) -> dict:
    """Compacta o stem vocal nas regiões de voz/canto detectadas pelo elemusic."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("O limiar de detecção deve estar entre 0 e 1")
    mix_16k = str(Path(output_dir) / "music-vad-mix-16khz.wav")
    vocal_16k = str(Path(output_dir) / "music-vad-vocals-16khz.wav")
    _make_16k_copy(mix_path, mix_16k)
    _make_16k_copy(vocal_path, vocal_16k)
    intervals = _detect_vocal_intervals(mix_16k, vocal_16k, threshold=threshold, device=device)
    if not intervals:
        return {"path": vocal_path, "time_map": [], "speech_regions": 0, "trimmed": False}

    trimmed = trim_audio_intervals(
        vocal_path,
        str(Path(output_dir) / "audio-music-vocals-trimmed.wav"),
        intervals,
        padding_seconds=padding_seconds,
    )
    return trimmed


def _detect_vocal_intervals(
    mix_path: str,
    vocal_path: str,
    *,
    threshold: float,
    device: str,
) -> list[dict]:
    try:
        import numpy as np
        import torch

        model, extractor, _config = _load_detector(device)
        with wave.open(mix_path, "rb") as mix, wave.open(vocal_path, "rb") as vocals:
            _validate_analysis_wav(mix)
            _validate_analysis_wav(vocals)
            mix_frames = mix.getnframes()
            duration_seconds = mix_frames / SAMPLE_RATE
            active_mask = np.zeros(math.ceil(duration_seconds * MASK_RATE), dtype=np.bool_)
            window_frames = WINDOW_SECONDS * SAMPLE_RATE
            hop_frames = HOP_SECONDS * SAMPLE_RATE
            pending_starts = []
            start_frame = 0

            def score_batch(starts: list[int]) -> None:
                mix_windows = np.stack([_read_window(mix, start, window_frames) for start in starts])
                vocal_windows = np.stack([_read_window(vocals, start, window_frames) for start in starts])
                features = extractor(vocal_windows, mix_windows)
                with torch.no_grad():
                    _clip_logits, frame_logits = model(features, return_frames=True)
                    probabilities = torch.sigmoid(frame_logits).cpu().numpy()
                vocal_probability = np.maximum(probabilities[:, 0, :], probabilities[:, 2, :])
                frame_seconds = WINDOW_SECONDS / FRAME_COUNT
                for row, window_start in zip(vocal_probability, starts):
                    window_start_seconds = window_start / SAMPLE_RATE
                    for frame_index, probability in enumerate(row):
                        if probability < threshold:
                            continue
                        interval_start = window_start_seconds + frame_index * frame_seconds
                        interval_end = window_start_seconds + (frame_index + 1) * frame_seconds
                        begin = max(0, int(math.floor(interval_start * MASK_RATE)))
                        end = min(len(active_mask), int(math.ceil(interval_end * MASK_RATE)))
                        active_mask[begin:end] = True

            while start_frame < mix_frames:
                pending_starts.append(start_frame)
                if len(pending_starts) == 16:
                    score_batch(pending_starts)
                    pending_starts.clear()
                start_frame += hop_frames
            if pending_starts:
                score_batch(pending_starts)

        return _mask_to_intervals(active_mask)
    except MusicVoiceDetectionError:
        raise
    except Exception as exc:
        raise MusicVoiceDetectionError("Falha ao analisar atividade vocal no stem musical") from exc


def _read_window(audio: wave.Wave_read, start_frame: int, window_frames: int):
    import numpy as np

    audio.setpos(min(start_frame, audio.getnframes()))
    frames = audio.readframes(window_frames)
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if len(samples) < window_frames:
        samples = np.pad(samples, (0, window_frames - len(samples)))
    return samples


def _mask_to_intervals(active_mask) -> list[dict]:
    intervals = []
    active_indexes = (active_mask != 0).nonzero()[0]
    if not len(active_indexes):
        return intervals
    start = previous = int(active_indexes[0])
    for index_value in active_indexes[1:]:
        index = int(index_value)
        if index != previous + 1:
            intervals.append({"start": start / MASK_RATE, "end": (previous + 1) / MASK_RATE})
            start = index
        previous = index
    intervals.append({"start": start / MASK_RATE, "end": (previous + 1) / MASK_RATE})
    return intervals


def _validate_analysis_wav(audio: wave.Wave_read) -> None:
    if (
        audio.getnchannels() != 1
        or audio.getsampwidth() != 2
        or audio.getframerate() != SAMPLE_RATE
        or audio.getcomptype() != "NONE"
    ):
        raise MusicVoiceDetectionError("A cópia de análise precisa ser WAV PCM mono a 16 kHz")


def _make_16k_copy(audio_path: str, output_path: str) -> None:
    try:
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-i", audio_path, "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-c:a", "pcm_s16le", "-f", "wav", output_path,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        raise MusicVoiceDetectionError("Não foi possível preparar as cópias para detectar canto") from exc
