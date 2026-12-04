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
        return {
            "id": self.id,
            "status": self.status,
            "options": self.options,
            "progress": self.progress,
            "current_step": self.current_step,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
