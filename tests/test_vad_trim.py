import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from pipeline.vad_trim import trim_silence


def write_silence(path, duration_seconds, sample_rate):
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        audio.writeframes(b"\0" * duration_seconds * sample_rate * 2)


class VadTrimTests(unittest.TestCase):
    def test_trim_keeps_four_second_margins_and_maps_original_positions(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            source = root / "source.wav"
            write_silence(source, duration_seconds=40, sample_rate=48_000)

            def fake_vad_copy(_source, vad_copy):
                write_silence(vad_copy, duration_seconds=40, sample_rate=16_000)

            with patch("pipeline.vad_trim._make_vad_copy", side_effect=fake_vad_copy), patch(
                "pipeline.vad_trim._detect_speech_regions",
                return_value=[{"start": 160_000, "end": 176_000}, {"start": 480_000, "end": 496_000}],
            ):
                result = trim_silence(str(source), str(root), padding_seconds=4)

            self.assertTrue(result["trimmed"])
            self.assertEqual(result["speech_regions"], 2)
            self.assertEqual(result["time_map"], [
                {"output_start_ms": 0, "output_end_ms": 9_000, "source_start_ms": 6_000, "source_end_ms": 15_000},
                {"output_start_ms": 9_000, "output_end_ms": 18_000, "source_start_ms": 26_000, "source_end_ms": 35_000},
            ])
            with wave.open(result["path"], "rb") as trimmed:
                self.assertEqual(trimmed.getframerate(), 48_000)
                self.assertEqual(round(trimmed.getnframes() / trimmed.getframerate()), 18)
