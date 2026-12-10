import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Job


class ReprocessRouteTests(unittest.TestCase):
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
        self.parent_id = str(uuid4())
        self.review_id = str(uuid4())
        media_path = Path(self.temp_dir.name) / "source.wav"
        media_path.write_bytes(b"source")
        self.original = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "text": "texto antigo"},
        ]
        with self.app.app_context():
            db.session.add_all([
                Job(
                    id=self.parent_id,
                    status="completed",
                    current_step="export_complete",
                    progress=100,
                    options={},
                    original_filename="source.wav",
                    media_path=str(media_path),
                    media_size_bytes=6,
                    media_duration_seconds=1,
                    media_format="wav",
                    has_video=False,
                    audio_stream_index=0,
                    transcript_segments=self.original,
                ),
                Job(
                    id=self.review_id,
                    status="completed",
                    current_step="reprocess_complete",
                    progress=100,
                    options={"reprocess_parent_id": self.parent_id},
                    original_filename="source.wav",
                    media_path=str(media_path),
                    media_size_bytes=6,
                    media_duration_seconds=1,
                    media_format="wav",
                    has_video=False,
                    audio_stream_index=0,
                    transcript_segments=[{
                        "id": "candidate-1",
                        "replacement_for": 1,
                        "start_ms": 0,
                        "end_ms": 1000,
                        "text": "texto corrigido",
                    }],
                ),
            ])
            db.session.commit()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.temp_dir.cleanup()

    def test_accept_saves_previous_revision_and_restore_returns_it(self):
        response = self.client.post(
            f"/api/jobs/{self.parent_id}/reprocess/accept",
            json={"reprocess_job_id": self.review_id, "candidate_ids": ["candidate-1"]},
        )
        self.assertEqual(response.status_code, 200)

        with self.app.app_context():
            parent = db.session.get(Job, self.parent_id)
            revision_id = parent.options["transcript_revisions"][0]["revision_id"]
            self.assertEqual(parent.transcript_segments[0]["text"], "texto corrigido")

        response = self.client.post(
            f"/api/jobs/{self.parent_id}/reprocess/restore",
            json={"revision_id": revision_id},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["job"]["transcript_segment_count"], 1)
        with self.app.app_context():
            parent = db.session.get(Job, self.parent_id)
            self.assertEqual(parent.transcript_segments[0]["text"], "texto antigo")

    def test_accept_rejects_review_that_is_not_complete(self):
        with self.app.app_context():
            review = db.session.get(Job, self.review_id)
            review.current_step = "reprocessing"
            review.status = "processing"
            db.session.commit()

        response = self.client.post(
            f"/api/jobs/{self.parent_id}/reprocess/accept",
            json={"reprocess_job_id": self.review_id, "candidate_ids": ["candidate-1"]},
        )
        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
