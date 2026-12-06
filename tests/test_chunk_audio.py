import tempfile
import unittest
import wave
from pathlib import Path

from pipeline.chunk_audio import chunk_audio


class ChunkAudioTests(unittest.TestCase):
    def test_accepts_chunk_durations_below_thirty_seconds(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            with wave.open(str(source_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(100)
                audio.writeframes(b"\0\0" * 3500)

            chunks = chunk_audio(
                str(source_path), temp_dir, chunk_seconds=10, overlap_seconds=2
            )

            self.assertEqual(len(chunks), 5)
            self.assertEqual(chunks[0]["duration_ms"], 10_000)

    def test_rejects_zero_or_more_than_sixty_seconds(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "1 e 60"):
                chunk_audio("unused.wav", temp_dir, chunk_seconds=0)
            with self.assertRaisesRegex(ValueError, "1 e 60"):
                chunk_audio("unused.wav", temp_dir, chunk_seconds=61)

    def test_none_keeps_entire_audio_in_one_chunk(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            with wave.open(str(source_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(100)
                audio.writeframes(b"\0\0" * 9500)

            chunks = chunk_audio(
                str(source_path), temp_dir, chunk_seconds=None, overlap_seconds=2
            )

            self.assertEqual(len(chunks), 1)
            self.assertEqual(chunks[0]["duration_ms"], 95_000)


if __name__ == "__main__":
    unittest.main()
