import unittest

from pipeline.reprocess_windows import build_reprocess_windows


class ReprocessWindowTests(unittest.TestCase):
    def test_groups_nearby_segments_with_shared_context(self):
        windows = build_reprocess_windows(
            [
                {"id": 1, "start_ms": 1000, "end_ms": 2000},
                {"id": 2, "start_ms": 2800, "end_ms": 3600},
            ],
            context_ms=500,
        )
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["segment_ids"], [1, 2])
        self.assertEqual(windows[0]["start_ms"], 500)
        self.assertEqual(windows[0]["end_ms"], 4100)

    def test_splits_windows_that_exceed_maximum(self):
        windows = build_reprocess_windows(
            [
                {"id": 1, "start_ms": 1000, "end_ms": 5000},
                {"id": 2, "start_ms": 6000, "end_ms": 10000},
            ],
            context_ms=1000,
            max_window_ms=7000,
        )
        self.assertEqual(len(windows), 2)


if __name__ == "__main__":
    unittest.main()
