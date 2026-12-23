import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Job


class ChunkSelectionRouteTests(unittest.TestCase):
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
        self.job_id = "00000000-0000-0000-0000-000000000001"
        media_dir = Path(self.temp_dir.name) / "uploads" / "sample"
        media_dir.mkdir(parents=True)
        media_path = media_dir / "source.wav"
        media_path.write_bytes(b"source")
        chunk_path = media_dir / "chunks" / "chunk_0000.wav"
        chunk_path.parent.mkdir()
        chunk_path.write_bytes(b"chunk")
        with self.app.app_context():
            db.session.add(Job(
                id=self.job_id,
                status="queued",
                current_step="chunks_ready",
                progress=40,
                options={},
                original_filename="source.wav",
                media_path=str(media_path),
                media_size_bytes=6,
                media_duration_seconds=5,
                media_format="wav",
                has_video=False,
                audio_stream_index=0,
                chunks=[{
                    "index": 0,
                    "path": str(chunk_path),
                    "start_ms": 0,
                    "end_ms": 5000,
                    "duration_ms": 5000,
                }],
            ))
            db.session.commit()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.temp_dir.cleanup()

    def test_selection_is_saved_and_enqueued(self):
        with patch("app.routes.jobs.enqueue_chunk_transcription") as enqueue:
            response = self.client.post(
                f"/api/jobs/{self.job_id}/chunks/selection",
                json={"chunks": [{"index": 0, "start_ms": 1200, "end_ms": 3500}]},
            )

        self.assertEqual(response.status_code, 202)
        enqueue.assert_called_once_with(self.job_id)
        with self.app.app_context():
            job = db.session.get(Job, self.job_id)
            self.assertEqual(job.options["chunk_selection"], [
                {"index": 0, "start_ms": 1200, "end_ms": 3500}
            ])

    def test_selection_rejects_interval_beyond_chunk_duration(self):
        response = self.client.post(
            f"/api/jobs/{self.job_id}/chunks/selection",
            json={"chunks": [{"index": 0, "start_ms": 1000, "end_ms": 5001}]},
        )

        self.assertEqual(response.status_code, 400)

    def test_sync_requires_all_chunks_to_remain_whole(self):
        with self.app.app_context():
            job = db.session.get(Job, self.job_id)
            job.options = {"mode": "sync"}
            db.session.commit()

        partial = self.client.post(
            f"/api/jobs/{self.job_id}/chunks/selection",
            json={"chunks": [{"index": 0, "start_ms": 500, "end_ms": 4500}]},
        )
        self.assertEqual(partial.status_code, 400)

        with patch("app.routes.jobs.enqueue_chunk_transcription") as enqueue:
            complete = self.client.post(
                f"/api/jobs/{self.job_id}/chunks/selection",
                json={"chunks": [{"index": 0, "start_ms": 0, "end_ms": 5000}]},
            )

        self.assertEqual(complete.status_code, 202)
        enqueue.assert_called_once_with(self.job_id)

    def test_chunks_endpoint_returns_audio_url_without_local_path(self):
        response = self.client.get(f"/api/jobs/{self.job_id}/chunks")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["chunks"][0]["audio_url"],
                         f"/api/jobs/{self.job_id}/chunks/0/audio")
        self.assertNotIn("path", response.json["chunks"][0])


if __name__ == "__main__":
    unittest.main()
