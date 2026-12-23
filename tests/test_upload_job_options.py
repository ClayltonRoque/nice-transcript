import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Job


class UploadJobOptionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        config = type(
            "TestConfig", (Config,),
            {
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "UPLOAD_DIR": str(Path(self.temp_dir.name) / "uploads"),
                "TESTING": True,
            },
        )
        self.app = create_app(config)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.temp_dir.cleanup()

    def _upload(self, fields, duration_seconds=10):
        data = {
            "mode": "speech",
            "asr_backend": "whisper",
            **fields,
            "file": (BytesIO(b"audio"), "sample.wav"),
        }
        with (
            patch("app.routes.jobs.probe_media", return_value={
                "duration_seconds": duration_seconds,
                "format": "wav",
                "has_video": False,
                "audio_stream_index": 0,
                "audio_offset_seconds": 0,
            }),
            patch("app.routes.jobs.enqueue_audio_preparation"),
        ):
            return self.client.post("/api/jobs", data=data, content_type="multipart/form-data")

    def test_direct_submission_uses_defaults_and_skips_manual_chunk_review(self):
        response = self._upload({
            "submission_path": "direct",
            "sample_rate_mode": "original",
            "use_vad": "false",
            "chunk_seconds": "10",
            "reprocess_at_end": "true",
            "language": "pt",
            "output_format": "lrc",
            "separate_vocals": "true",
        })

        self.assertEqual(response.status_code, 202)
        with self.app.app_context():
            job = db.session.get(Job, response.json["job"]["id"])
            self.assertEqual(job.options["sample_rate_mode"], "16khz")
            self.assertTrue(job.options["use_vad"])
            self.assertEqual(job.options["chunk_seconds"], 45)
            self.assertFalse(job.options["reprocess_at_end"])
            self.assertEqual(job.options["language"], "auto")
            self.assertEqual(job.options["output_format"], "srt")
            self.assertFalse(job.options["separate_vocals"])
            self.assertTrue(job.options["auto_select_chunks"])

    def test_manual_review_path_does_not_reuse_cached_transcriptions(self):
        with patch("app.routes.jobs.find_completed_cached_job") as cache_lookup:
            response = self._upload({
                "submission_path": "custom",
                "auto_select_chunks": "false",
            })

        self.assertEqual(response.status_code, 202)
        cache_lookup.assert_not_called()

    def test_direct_submission_can_disable_recommended_filters(self):
        response = self._upload({
            "submission_path": "direct",
            "use_recommended": "false",
        })

        self.assertEqual(response.status_code, 202)
        with self.app.app_context():
            job = db.session.get(Job, response.json["job"]["id"])
            self.assertFalse(job.options["use_vad"])
            self.assertFalse(job.options["separate_vocals"])

    def test_direct_music_uses_demucs_when_recommendations_are_enabled(self):
        response = self._upload({
            "mode": "music",
            "submission_path": "direct",
            "use_recommended": "true",
        })

        self.assertEqual(response.status_code, 202)
        with self.app.app_context():
            job = db.session.get(Job, response.json["job"]["id"])
            self.assertFalse(job.options["use_vad"])
            self.assertTrue(job.options["separate_vocals"])

    def test_sync_requires_qwen3_and_text(self):
        missing_text = self._upload({
            "mode": "sync",
            "asr_backend": "qwen3",
            "qwen_model": "1.7b",
        })
        direct_sync = self._upload({
            "mode": "sync",
            "asr_backend": "qwen3",
            "submission_path": "direct",
            "known_lyrics": "Texto para alinhar",
        })
        wrong_backend = self._upload({
            "mode": "sync",
            "asr_backend": "whisper",
            "known_lyrics": "Texto para alinhar",
        })

        self.assertEqual(missing_text.status_code, 400)
        self.assertIn("texto", missing_text.json["error"]["message"])
        self.assertEqual(direct_sync.status_code, 400)
        self.assertEqual(wrong_backend.status_code, 400)
        self.assertIn("Qwen3", wrong_backend.json["error"]["message"])

    def test_sync_rejects_media_longer_than_forced_alignment_limit(self):
        response = self._upload({
            "mode": "sync",
            "asr_backend": "qwen3",
            "known_lyrics": "Texto para alinhar",
        }, duration_seconds=301)

        self.assertEqual(response.status_code, 400)
        self.assertIn("5 minutos", response.json["error"]["message"])

    def test_sync_job_uses_qwen_and_disables_vad(self):
        response = self._upload({
            "mode": "sync",
            "asr_backend": "qwen3",
            "qwen_model": "0.6b",
            "known_lyrics": "Texto para alinhar",
            "use_vad": "true",
        })

        self.assertEqual(response.status_code, 202)
        with self.app.app_context():
            job = db.session.get(Job, response.json["job"]["id"])
            self.assertEqual(job.options["mode"], "sync")
            self.assertEqual(job.options["asr_backend"], "qwen3")
            self.assertEqual(job.options["qwen_model"], "0.6b")
            self.assertFalse(job.options["use_vad"])
            self.assertFalse(job.options["separate_vocals"])


if __name__ == "__main__":
    unittest.main()
