import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from pipeline.audio_regions import trim_audio_intervals
from pipeline.music_vad import _detect_energy_vocal_intervals, _mask_to_intervals


class MusicVocalActivityTests(unittest.TestCase):
    def test_energy_fallback_removes_long_silence_from_vocal_stem(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "vocal.wav"
            sample_rate = 16_000
            tone = b"\x00\x10" * (sample_rate * 2)
            silence = b"\0" * (sample_rate * 3 * 2)
            with wave.open(str(source_path), "wb") as source:
                source.setnchannels(1)
                source.setsampwidth(2)
                source.setframerate(sample_rate)
                source.writeframes(tone)
                source.writeframes(silence)
                source.writeframes(tone)

            intervals = _detect_energy_vocal_intervals(str(source_path))

            self.assertEqual(len(intervals), 2)
            self.assertLess(intervals[0]["start"], 0.2)
            self.assertGreater(intervals[0]["end"], 1.8)
            self.assertLess(intervals[1]["start"], 5.2)

    def test_converts_detected_frames_to_vocal_intervals(self):
        mask = np.zeros(800, dtype=np.bool_)
        mask[100:200] = True
        mask[500:550] = True

        self.assertEqual(
            _mask_to_intervals(mask),
            [{"start": 1.0, "end": 2.0}, {"start": 5.0, "end": 5.5}],
        )

    def test_trims_stem_regions_and_keeps_source_time_map(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "vocal.wav"
            with wave.open(str(source_path), "wb") as source:
                source.setnchannels(1)
                source.setsampwidth(2)
                source.setframerate(100)
                source.writeframes(b"\x01\x00" * 1_000)

            result = trim_audio_intervals(
                str(source_path),
                str(Path(temp_dir) / "trimmed.wav"),
                [{"start": 2, "end": 3}, {"start": 5, "end": 6}],
                padding_seconds=1,
            )

            self.assertTrue(result["trimmed"])
            self.assertEqual(result["time_map"], [{
                "output_start_ms": 0,
                "output_end_ms": 6_000,
                "source_start_ms": 1_000,
                "source_end_ms": 7_000,
            }])


if __name__ == "__main__":
    unittest.main()
