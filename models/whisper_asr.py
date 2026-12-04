"""Adaptador do Whisper executado pelo backend faster-whisper."""

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def _load_model(model_name: str, device: str, compute_type: str, download_root: str):
    from faster_whisper import WhisperModel

    Path(download_root).mkdir(parents=True, exist_ok=True)
    return WhisperModel(
        model_name,
        device=device,
        compute_type=compute_type,
        download_root=download_root,
    )


class WhisperASR:
    """Transcreve um arquivo de áudio em segmentos com tempos locais ao chunk."""

    def __init__(
        self,
        *,
        model_name: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        beam_size: int = 5,
        download_root: str = "models_cache",
    ) -> None:
        self.beam_size = beam_size
        self.model = _load_model(model_name, device, compute_type, download_root)

    def transcribe_chunk(self, audio_path: str, language: str | None = None) -> dict:
        """Retorna segmentos relativos ao início deste chunk, sem offsets globais."""
        language = None if language is None or language.lower() == "auto" else language
        segments, info = self.model.transcribe(
            audio_path,
            language=language,
            task="transcribe",
            beam_size=self.beam_size,
            condition_on_previous_text=False,
            vad_filter=False,
        )

        rows = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            start_ms = max(0, round(float(segment.start) * 1000))
            end_ms = max(start_ms, round(float(segment.end) * 1000))
            rows.append(
                {
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": text,
                    "avg_logprob": float(segment.avg_logprob),
                    "no_speech_probability": float(segment.no_speech_prob),
                }
            )

        return {
            "segments": rows,
            "detected_language": info.language,
            "language_probability": float(info.language_probability),
        }
