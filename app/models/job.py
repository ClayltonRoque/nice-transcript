"""Registro persistente de trabalhos de transcrição."""

from datetime import datetime, timezone
from uuid import uuid4

from app.extensions import db


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Job(db.Model):
    """Estado e opções de um processamento de mídia."""

    __tablename__ = "jobs"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('queued', 'processing', 'completed', 'failed')",
            name="ck_jobs_status",
        ),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid4()))
    status = db.Column(db.String(20), nullable=False, default="queued", index=True)
    options = db.Column(db.JSON, nullable=False, default=dict)
    processing_cache_key = db.Column(db.String(64), nullable=True, index=True)
    original_filename = db.Column(db.String(255), nullable=False)
    media_path = db.Column(db.String(1024), nullable=False)
    media_size_bytes = db.Column(db.BigInteger, nullable=False)
    media_duration_seconds = db.Column(db.Float, nullable=False)
    media_format = db.Column(db.String(100), nullable=False)
    has_video = db.Column(db.Boolean, nullable=False, default=False)
    audio_stream_index = db.Column(db.Integer, nullable=False)
    audio_path = db.Column(db.String(1024), nullable=True)
    audio_duration_seconds = db.Column(db.Float, nullable=True)
    audio_offset_seconds = db.Column(db.Float, nullable=True)
    audio_sample_rate = db.Column(db.Integer, nullable=True)
    audio_channels = db.Column(db.Integer, nullable=True)
    audio_prepared_at = db.Column(db.DateTime(timezone=True), nullable=True)
    chunks = db.Column(db.JSON, nullable=False, default=list)
    raw_segments = db.Column(db.JSON, nullable=False, default=list)
    transcript_segments = db.Column(db.JSON, nullable=False, default=list)
    detected_language = db.Column(db.String(20), nullable=True)
    language_probability = db.Column(db.Float, nullable=True)
    chunks_completed = db.Column(db.Integer, nullable=False, default=0)
    retry_count = db.Column(db.Integer, nullable=False, default=0)
    progress = db.Column(db.SmallInteger, nullable=False, default=0)
    current_step = db.Column(db.String(80), nullable=True)
    error_message = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def to_dict(self) -> dict:
        """Representação serializável do registro, sem dados da mídia."""
        public_options = {
            key: value for key, value in (self.options or {}).items()
            if key not in {"vad_time_map", "edge_padding_ms", "inference_audio_path", "audio_source", "chunk_selection", "transcript_revisions"}
        }
        revisions = (self.options or {}).get("transcript_revisions", [])
        transcript_count = (
            len(self.transcript_segments or [])
            if self.current_step in {"merge_complete", "export_complete", "reprocess_complete"}
            else len(self.raw_segments or [])
        )
        return {
            "id": self.id,
            "status": self.status,
            "options": public_options,
            "original_filename": self.original_filename,
            "media_size_bytes": self.media_size_bytes,
            "media_duration_seconds": self.media_duration_seconds,
            "media_format": self.media_format,
            "has_video": self.has_video,
            "audio_prepared": self.audio_path is not None,
            "audio_duration_seconds": self.audio_duration_seconds,
            "audio_offset_seconds": self.audio_offset_seconds,
            "audio_sample_rate": self.audio_sample_rate,
            "chunk_count": len(self.chunks or []),
            "selected_chunk_count": len((self.options or {}).get("chunk_selection", [])),
            "chunks_completed": self.chunks_completed,
            "retry_count": self.retry_count,
            "detected_language": self.detected_language,
            "transcript_segment_count": transcript_count,
            "progress": self.progress,
            "current_step": self.current_step,
            "error_message": self.error_message,
            "transcript_revision_ids": [
                {
                    "revision_id": item.get("revision_id"),
                    "type": item.get("type", "snapshot"),
                    "job_id": item.get("job_id"),
                }
                for item in revisions
                if item.get("revision_id")
            ],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
