import unittest

from pipeline.asr_quality import evaluate_segment_quality


class AsrQualityTests(unittest.TestCase):
    def test_whisper_low_logprob_is_critical(self):
        quality = evaluate_segment_quality(
            {"text": "fala duvidosa", "start_ms": 0, "end_ms": 1000, "avg_logprob": -1.8, "no_speech_probability": 0.1}
        )
        self.assertEqual(quality["quality_level"], "critical")
        self.assertIn("low_logprob", quality["quality_reasons"])

    def test_whisper_good_segment_is_good(self):
        quality = evaluate_segment_quality(
            {"text": "fala clara", "start_ms": 0, "end_ms": 1000, "avg_logprob": -0.3, "no_speech_probability": 0.02}
        )
        self.assertEqual(quality["quality_level"], "good")
        self.assertEqual(quality["quality_source"], "native")

    def test_qwen_exposes_heuristic_source(self):
        quality = evaluate_segment_quality(
            {"text": "texto texto texto", "start_ms": 0, "end_ms": 1000}, backend="qwen3"
        )
        self.assertEqual(quality["quality_source"], "heuristic")
        self.assertIn("repeated_text", quality["quality_reasons"])


if __name__ == "__main__":
    unittest.main()
