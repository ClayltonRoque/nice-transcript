import tempfile
import unittest
import wave
from pathlib import Path

from pipeline.audio_padding import add_edge_silence


class AudioPaddingTests(unittest.TestCase):
    def test_adds_one_second_of_silence_to_both_edges(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.wav"
            with wave.open(str(source_path), "wb") as source:
                source.setnchannels(1)
                source.setsampwidth(2)
                source.setframerate(10)
                source.writeframes(b"\x01\x00" * 20)

            padded_path = add_edge_silence(str(source_path), temp_dir, seconds=1)

            with wave.open(padded_path, "rb") as padded:
                self.assertEqual(padded.getnframes(), 40)
                frames = padded.readframes(40)
            self.assertEqual(frames[:20], b"\0" * 20)
            self.assertEqual(frames[20:60], b"\x01\x00" * 20)
            self.assertEqual(frames[60:], b"\0" * 20)


if __name__ == "__main__":
    unittest.main()
