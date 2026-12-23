import tempfile
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import inspect, text

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Job
from app.schema import upgrade_local_schema
from storage.processing_cache import build_processing_cache_key, create_upload_directory_name


class ProcessingCacheTests(unittest.TestCase):
    def test_cache_key_uses_content_and_processing_options_but_not_export_format(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            media_path = Path(temp_dir) / "audio.wav"
            media_path.write_bytes(b"audio-content")
            options = {
                "mode": "speech",
                "asr_backend": "whisper",
                "language": "pt",
                "sample_rate_mode": "16khz",
                "use_vad": True,
                "chunk_seconds": 45,
                "reprocess_at_end": False,
                "auto_select_chunks": False,
                "separate_vocals": False,
                "known_lyrics": "",
                "output_format": "srt",
            }
            config = {
                "WHISPER_MODEL": "small",
                "WHISPER_COMPUTE_TYPE": "int8",
                "WHISPER_BEAM_SIZE": 5,
            }

            first_key = build_processing_cache_key(str(media_path), options, config)
            txt_options = {**options, "output_format": "txt"}
            different_options = {**options, "chunk_seconds": 10}
            reprocess_options = {**options, "reprocess_at_end": True}
            automatic_options = {**options, "auto_select_chunks": True}

            self.assertEqual(first_key, build_processing_cache_key(str(media_path), txt_options, config))
            self.assertNotEqual(first_key, build_processing_cache_key(str(media_path), different_options, config))
            self.assertNotEqual(first_key, build_processing_cache_key(str(media_path), reprocess_options, config))
            self.assertNotEqual(first_key, build_processing_cache_key(str(media_path), automatic_options, config))
            media_path.write_bytes(b"different-content")
            self.assertNotEqual(first_key, build_processing_cache_key(str(media_path), options, config))

    def test_upload_directory_contains_safe_filename_random_suffix_and_job_id(self):
        first = create_upload_directory_name("../my recording.wav", "job-one")
        second = create_upload_directory_name("../my recording.wav", "job-two")

        self.assertRegex(first, r"^my_recording\.wav-[0-9a-f]{16}-job-one$")
        self.assertNotEqual(first, second)

    def test_existing_sqlite_database_gets_cache_column_and_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            test_config = type(
                "SchemaTestConfig",
                (Config,),
                {
                    "SQLALCHEMY_DATABASE_URI": "sqlite://",
                    "UPLOAD_DIR": str(Path(temp_dir) / "uploads"),
                    "TESTING": True,
                },
            )
            app = create_app(test_config)
            with app.app_context():
                db.session.execute(text("DROP INDEX ix_jobs_processing_cache_key"))
                db.session.execute(text("ALTER TABLE jobs DROP COLUMN processing_cache_key"))
                db.session.commit()

                upgrade_local_schema()

                columns = {column["name"] for column in inspect(db.engine).get_columns("jobs")}
                indexes = {index["name"] for index in inspect(db.engine).get_indexes("jobs")}
                self.assertIn("processing_cache_key", columns)
                self.assertIn("ix_jobs_processing_cache_key", indexes)

    def test_upload_saves_automatic_reprocessing_option(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            test_config = type(
                "ReprocessOptionTestConfig",
                (Config,),
                {
                    "SQLALCHEMY_DATABASE_URI": "sqlite://",
                    "UPLOAD_DIR": str(Path(temp_dir) / "uploads"),
                    "TESTING": True,
                },
            )
            app = create_app(test_config)
            with patch(
                "app.routes.jobs.probe_media",
                return_value={
                    "duration_seconds": 1.0,
                    "format": "wav",
                    "has_video": False,
                    "audio_stream_index": 0,
                    "audio_offset_seconds": 0.0,
                },
            ), patch("app.routes.jobs.enqueue_audio_preparation") as enqueue:
                response = app.test_client().post(
                    "/api/jobs",
                    data={
                        "file": (BytesIO(b"automatic-reprocess-upload"), "voice.wav"),
                        "reprocess_at_end": "true",
                        "chunk_seconds": "45",
                    },
                    content_type="multipart/form-data",
                )

            self.assertEqual(response.status_code, 202)
            job_id = response.json["job"]["id"]
            enqueue.assert_called_once_with(job_id)
            with app.app_context():
                job = db.session.get(Job, job_id)
                self.assertTrue(job.options["reprocess_at_end"])

    def test_upload_reuses_completed_job_when_content_and_settings_match(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            upload_root = Path(temp_dir) / "uploads"
            upload_root.mkdir()
            prior_dir = upload_root / "voice-1234567890abcdef-prior-job"
            prior_dir.mkdir()
            source_path = prior_dir / "voice.wav"
            source_path.write_bytes(b"same-upload-bytes")
            audio_path = prior_dir / "audio.wav"
            audio_path.write_bytes(b"prepared-audio")
            chunk_path = prior_dir / "chunk.wav"
            chunk_path.write_bytes(b"prepared-chunk")

            test_config = type(
                "CacheTestConfig",
                (Config,),
                {
                    "SQLALCHEMY_DATABASE_URI": "sqlite://",
                    "UPLOAD_DIR": str(upload_root),
                    "TESTING": True,
                },
            )
            app = create_app(test_config)
            options = {
                "mode": "speech",
                "asr_backend": "whisper",
                "language": "auto",
                "sample_rate_mode": "16khz",
                "use_vad": True,
                "chunk_seconds": 45,
                "output_format": "srt",
                "separate_vocals": False,
                "known_lyrics": "",
                "auto_select_chunks": True,
            }
            with app.app_context():
                cache_key = build_processing_cache_key(str(source_path), options, app.config)
                prior_job = Job(
                    id=str(uuid4()),
                    status="completed",
                    current_step="export_complete",
                    progress=100,
                    options=options,
                    processing_cache_key=cache_key,
                    original_filename="voice.wav",
                    media_path=str(source_path),
                    media_size_bytes=source_path.stat().st_size,
                    media_duration_seconds=1.0,
                    media_format="wav",
                    has_video=False,
                    audio_stream_index=0,
                    audio_path=str(audio_path),
                    audio_duration_seconds=1.0,
                    audio_offset_seconds=0.0,
                    audio_sample_rate=16_000,
                    audio_channels=1,
                    chunks=[{"index": 0, "path": str(chunk_path)}],
                    transcript_segments=[{"id": 1, "start_ms": 0, "end_ms": 500, "text": "fala"}],
                    finished_at=datetime.now(timezone.utc),
                )
                db.session.add(prior_job)
                db.session.commit()
                prior_id = prior_job.id

            with patch(
                "app.routes.jobs.probe_media",
                return_value={
                    "duration_seconds": 1.0,
                    "format": "wav",
                    "has_video": False,
                    "audio_stream_index": 0,
                    "audio_offset_seconds": 0.0,
                },
            ), patch("app.routes.jobs.enqueue_audio_preparation") as enqueue:
                response = app.test_client().post(
                    "/api/jobs",
                    data={
                        "file": (BytesIO(b"same-upload-bytes"), "voice.wav"),
                        "auto_select_chunks": "true",
                    },
                    content_type="multipart/form-data",
                )

            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json["cache_hit"])
            self.assertEqual(response.json["job"]["id"], prior_id)
            enqueue.assert_not_called()
            self.assertEqual(list(upload_root.iterdir()), [prior_dir])


if __name__ == "__main__":
    unittest.main()
