"""Adaptador para Qwen3-ASR e alinhamento de timestamps."""


LANGUAGE_NAMES = {
    "ar": "Arabic", "de": "German", "en": "English", "es": "Spanish",
    "fr": "French", "hi": "Hindi", "it": "Italian", "ja": "Japanese",
    "ko": "Korean", "pt": "Portuguese", "ru": "Russian", "zh": "Chinese",
}


class Qwen3ASR:
    def __init__(
        self,
        model_name="Qwen/Qwen3-ASR-1.7B",
        aligner_name="Qwen/Qwen3-ForcedAligner-0.6B",
        device="cpu",
        dtype="bfloat16",
        max_inference_batch_size=1,
        max_new_tokens=512,
    ):
        try:
            import torch
            from qwen_asr import Qwen3ASRModel
        except ImportError as exc:
            raise RuntimeError("Qwen3-ASR não está instalado") from exc
        dtype = str(dtype).lower()
        dtype_map = {
            "float32": torch.float32,
            "float16": torch.float16,
            "bfloat16": torch.bfloat16,
        }
        if dtype not in dtype_map:
            raise ValueError("QWEN3_DTYPE deve ser float32, float16 ou bfloat16")
        torch_dtype = dtype_map[dtype]
        device_map = "cpu" if device == "cpu" else device
        self.device = device
        self.aligner_name = aligner_name
        self.model = Qwen3ASRModel.from_pretrained(
            model_name,
            dtype=torch_dtype,
            device_map=device_map,
            forced_aligner=aligner_name,
            forced_aligner_kwargs={"dtype": torch_dtype, "device_map": device_map},
            max_inference_batch_size=max(1, int(max_inference_batch_size)),
            max_new_tokens=max(64, int(max_new_tokens)),
        )
        self._aligner = None
        self._dtype = torch_dtype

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
            self._aligner = Qwen3ForcedAligner.from_pretrained(
                self.aligner_name, dtype=self._dtype,
                device_map="cpu" if self.device == "cpu" else self.device,
            )
        result = self._aligner.align(audio=audio_path, text=text, language=LANGUAGE_NAMES.get(language, language))[0]
        return [
            {"text": str(word.text), "start_ms": round(float(word.start_time) * 1000),
             "end_ms": round(float(word.end_time) * 1000), "alignment_status": "aligned"}
            for word in result
        ]
