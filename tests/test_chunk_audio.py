import tempfile
import unittest
import wave
from pathlib import Path

from pipeline.chunk_audio import chunk_audio, crop_audio_chunk


class ChunkAudioTests(unittest.TestCase):
    def test_crop_audio_chunk_writes_selected_local_interval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            target_path = Path(temp_dir) / "selected.wav"
            samples = b"".join(value.to_bytes(2, "little", signed=True) for value in range(1000))
            with wave.open(str(source_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(1000)
                audio.writeframes(samples)

            crop_audio_chunk(str(source_path), str(target_path), 250, 750)

            with wave.open(str(target_path), "rb") as cropped:
                self.assertEqual(cropped.getnframes(), 500)
                self.assertEqual(cropped.readframes(2), samples[500:504])

    def test_crop_accepts_duration_rounded_above_the_last_frame(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            chunks_dir = Path(temp_dir) / "chunks"
            chunk_path = Path(temp_dir) / "selected.wav"
            frame_count = 164_366
            with wave.open(str(source_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16_000)
                audio.writeframes(b"\0\0" * frame_count)

            chunk = chunk_audio(str(source_path), str(chunks_dir), chunk_seconds=None)[0]
            crop_audio_chunk(
                chunk["path"],
                str(chunk_path),
                0,
                chunk["duration_ms"],
            )

            with wave.open(str(chunk_path), "rb") as cropped:
                self.assertEqual(cropped.getnframes(), frame_count)

    def test_crop_still_rejects_end_beyond_rounded_chunk_duration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            target_path = Path(temp_dir) / "selected.wav"
            with wave.open(str(source_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16_000)
                audio.writeframes(b"\0\0" * 164_366)

            with self.assertRaisesRegex(ValueError, "ultrapassa"):
                crop_audio_chunk(str(source_path), str(target_path), 0, 10_274)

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
