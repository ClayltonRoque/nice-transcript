import unittest
from types import SimpleNamespace

from pipeline.merge_segments import merge_segments


class VadTimestampMappingTests(unittest.TestCase):
    def test_merge_restores_timestamps_across_removed_silence(self):
        job = SimpleNamespace(
            chunks=[
                {"index": 0, "start_ms": 0, "end_ms": 15_000},
                {"index": 1, "start_ms": 13_000, "end_ms": 20_000},
            ],
            raw_segments=[
                {"chunk_index": 0, "start_ms": 8_000, "end_ms": 9_000, "text": "primeiro"},
                {"chunk_index": 1, "start_ms": 0, "end_ms": 1_000, "text": "segundo"},
            ],
            options={"vad_time_map": [
                {"output_start_ms": 0, "output_end_ms": 10_000, "source_start_ms": 36_000, "source_end_ms": 46_000},
                {"output_start_ms": 10_000, "output_end_ms": 20_000, "source_start_ms": 200_000, "source_end_ms": 210_000},
            ]},
            audio_offset_seconds=0,
            media_duration_seconds=240,
        )

        result = merge_segments(job)

        self.assertEqual(
            [(segment["start_ms"], segment["end_ms"]) for segment in result],
            [(44_000, 45_000), (203_000, 204_000)],
        )
