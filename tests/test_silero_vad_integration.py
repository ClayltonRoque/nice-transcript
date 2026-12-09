"""Teste opcional do modelo Silero com fala e silêncios conhecidos.

Execute com:
    python3 -m unittest tests.test_silero_vad_integration -v

O teste é ignorado quando as dependências do modelo ou o espeak não estão
instalados. Diferentemente dos testes unitários de ``vad_trim``, este teste
executa o modelo real e verifica que ele encontra duas regiões de fala sem
considerar os silêncios intermediário e das bordas como fala.
"""

import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from pipeline.vad_trim import _detect_speech_regions, trim_silence


HAS_SILERO = all(shutil.which(command) for command in ("espeak", "ffmpeg"))
try:
    import torch  # noqa: F401
    import silero_vad  # noqa: F401
except ImportError:
    HAS_SILERO = False


@unittest.skipUnless(HAS_SILERO, "requer espeak, ffmpeg, torch e silero-vad")
class SileroVadIntegrationTests(unittest.TestCase):
    def test_finds_speech_and_removes_known_silences(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            source = self._make_fixture(root)
            analysis = root / "analysis.wav"
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-y", "-i", str(source), "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", str(analysis),
                ],
                check=True,
            )

            regions = _detect_speech_regions(
                str(analysis),
                threshold=0.5,
                min_speech_duration_ms=250,
                min_silence_duration_ms=300,
            )
            with wave.open(str(root / "normalized-speech-a.wav"), "rb") as first, wave.open(
                str(root / "normalized-speech-b.wav"), "rb"
            ) as second:
                first_duration = first.getnframes() / first.getframerate()
                second_start = 1.0 + first_duration + 2.0
                second_end = second_start + second.getnframes() / second.getframerate()
            self.assertGreaterEqual(len(regions), 2)
            self.assertTrue(any(region["start"] / 16_000 < 1.0 + first_duration and region["end"] / 16_000 > 1.0 for region in regions))
            self.assertTrue(any(region["start"] / 16_000 < second_end and region["end"] / 16_000 > second_start for region in regions))
            middle_silence_start = 1.0 + first_duration
            middle_silence_end = second_start
            middle_core_start = middle_silence_start + 0.5
            middle_core_end = middle_silence_end - 0.5
            self.assertFalse(
                any(
                    region["start"] / 16_000 < middle_core_end
                    and region["end"] / 16_000 > middle_core_start
                    for region in regions
                )
            )

            result = trim_silence(
                str(source),
                str(root),
                padding_seconds=0.2,
                threshold=0.5,
                min_speech_duration_ms=250,
                min_silence_duration_ms=300,
            )
            self.assertTrue(result["trimmed"])
            self.assertLess(result["time_map"][0]["source_start_ms"], 1_000)
            self.assertGreater(result["time_map"][-1]["source_end_ms"], 6_000)
            self.assertLess(result["time_map"][-1]["output_end_ms"], 8_000)

    @staticmethod
    def _make_fixture(root: Path) -> Path:
        speech_a = root / "speech-a.wav"
        speech_b = root / "speech-b.wav"
        for output, text in ((speech_a, "This is a speech test."), (speech_b, "The second sentence is here.")):
            subprocess.run(["espeak", "-w", str(output), text], check=True)

        normalized = []
        for source in (speech_a, speech_b):
            target = root / f"normalized-{source.name}"
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-y", "-i", str(source), "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", str(target),
                ],
                check=True,
            )
            normalized.append(target)

        output = root / "fixture.wav"
        with wave.open(str(normalized[0]), "rb") as first, wave.open(str(normalized[1]), "rb") as second:
            silence = b"\0" * first.getframerate() * 2 * 1
            middle_silence = b"\0" * first.getframerate() * 2 * 2
            with wave.open(str(output), "wb") as target:
                target.setnchannels(1)
                target.setsampwidth(2)
                target.setframerate(16_000)
                target.writeframes(silence)
                target.writeframes(first.readframes(first.getnframes()))
                target.writeframes(middle_silence)
                target.writeframes(second.readframes(second.getnframes()))
                target.writeframes(silence)
        return output
