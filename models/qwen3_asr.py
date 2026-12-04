"""Adaptador opcional para Qwen3-ASR e alinhamento de timestamps."""


LANGUAGE_NAMES = {
    "ar": "Arabic", "de": "German", "en": "English", "es": "Spanish",
    "fr": "French", "hi": "Hindi", "it": "Italian", "ja": "Japanese",
    "ko": "Korean", "pt": "Portuguese", "ru": "Russian", "zh": "Chinese",
}


class Qwen3ASR:
    def __init__(self, model_name="Qwen/Qwen3-ASR-0.6B", aligner_name="Qwen/Qwen3-ForcedAligner-0.6B", device="cpu"):
        try:
            import torch
            from qwen_asr import Qwen3ASRModel
        except ImportError as exc:
            raise RuntimeError("Backend Qwen3 indisponível. Instale o extra qwen.") from exc
        dtype = torch.float32 if device == "cpu" else torch.float16
        device_map = "cpu" if device == "cpu" else device
        self.device = device
        self.aligner_name = aligner_name
        self.model = Qwen3ASRModel.from_pretrained(
            model_name,
            dtype=dtype,
            device_map=device_map,
            forced_aligner=aligner_name,
            forced_aligner_kwargs={"dtype": dtype, "device_map": device_map},
            max_new_tokens=1024,
        )
        self._aligner = None

    def transcribe_chunk(self, audio_path: str, language: str = "auto") -> dict:
        results = self.model.transcribe(
            audio=audio_path,
            language=None if language == "auto" else LANGUAGE_NAMES.get(language, language),
            return_time_stamps=True,
        )
        result = results[0]
        segments = []
        for item in getattr(result, "time_stamps", None) or []:
            start = float(getattr(item, "start_time", item.get("start_time", 0) if isinstance(item, dict) else 0))
            end = float(getattr(item, "end_time", item.get("end_time", start) if isinstance(item, dict) else start))
            text = str(getattr(item, "text", item.get("text", "") if isinstance(item, dict) else "")).strip()
            if text and end > start:
                segments.append({"text": text, "start_ms": round(start * 1000), "end_ms": round(end * 1000), "alignment_status": "aligned"})
        return {
            "detected_language": getattr(result, "language", None),
            "language_probability": None,
            "segments": segments,
        }

    def align_text(self, audio_path: str, text: str, language: str) -> list[dict]:
        if not text.strip():
            return []
        if self._aligner is None:
            from qwen_asr import Qwen3ForcedAligner
            import torch
            dtype = torch.float32 if self.device == "cpu" else torch.float16
            self._aligner = Qwen3ForcedAligner.from_pretrained(
                self.aligner_name, dtype=dtype,
                device_map="cpu" if self.device == "cpu" else self.device,
            )
        result = self._aligner.align(audio=audio_path, text=text, language=LANGUAGE_NAMES.get(language, language))[0]
        return [
            {"text": str(word.text), "start_ms": round(float(word.start_time) * 1000),
             "end_ms": round(float(word.end_time) * 1000), "alignment_status": "aligned"}
            for word in result
        ]
