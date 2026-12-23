import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.vocal_separation import separate_vocals


class VocalSeparationTests(unittest.TestCase):
    @patch("pipeline.vocal_separation.subprocess.run")
    def test_demucs_does_not_read_from_worker_terminal(self, run):
        with tempfile.TemporaryDirectory() as temp_dir:
            def complete_command(command, **kwargs):
                if command[1:3] == ["-m", "demucs"]:
                    vocals_path = (
                        Path(command[command.index("-o") + 1])
                        / "htdemucs"
                        / "track"
                        / "vocals.wav"
                    )
                    vocals_path.parent.mkdir(parents=True)
                    vocals_path.write_bytes(b"vocal stem")
                else:
                    Path(command[-1]).write_bytes(b"x" * 45)

            run.side_effect = complete_command

            result = separate_vocals(
                str(Path(temp_dir) / "input.wav"),
                temp_dir,
            )

            self.assertEqual(run.call_args_list[0].args[0][0], sys.executable)
            self.assertIs(
                run.call_args_list[0].kwargs["stdin"],
                subprocess.DEVNULL,
            )
            self.assertEqual(result, str(Path(temp_dir) / "vocals-mono.wav"))
