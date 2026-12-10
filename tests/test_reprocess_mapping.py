import unittest

from pipeline.vad_trim import map_source_time


class ReprocessMappingTests(unittest.TestCase):
    def test_maps_context_inside_removed_silence_to_compact_boundary(self):
        time_map = [
            {"output_start_ms": 0, "output_end_ms": 1000, "source_start_ms": 2000, "source_end_ms": 3000},
            {"output_start_ms": 1000, "output_end_ms": 2000, "source_start_ms": 5000, "source_end_ms": 6000},
        ]
        self.assertEqual(map_source_time(1500, time_map, is_end=False), 0)
        self.assertEqual(map_source_time(3500, time_map, is_end=True), 1000)

    def test_maps_inside_compact_region(self):
        time_map = [{"output_start_ms": 100, "output_end_ms": 1100, "source_start_ms": 2000, "source_end_ms": 3000}]
        self.assertEqual(map_source_time(2500, time_map, is_end=False), 600)


if __name__ == "__main__":
    unittest.main()
