"""Migrações pequenas e aditivas para o banco SQLite local de desenvolvimento."""

from sqlalchemy import inspect

from app.extensions import db


SQLITE_JOB_COLUMNS = {
    "original_filename": "VARCHAR(255) NOT NULL DEFAULT ''",
    "media_path": "VARCHAR(1024) NOT NULL DEFAULT ''",
    "processing_cache_key": "VARCHAR(64)",
    "media_size_bytes": "BIGINT NOT NULL DEFAULT 0",
    "media_duration_seconds": "FLOAT NOT NULL DEFAULT 0",
    "media_format": "VARCHAR(100) NOT NULL DEFAULT ''",
    "has_video": "BOOLEAN NOT NULL DEFAULT 0",
    "audio_stream_index": "INTEGER NOT NULL DEFAULT 0",
    "audio_path": "VARCHAR(1024)",
    "audio_duration_seconds": "FLOAT",
    "audio_offset_seconds": "FLOAT",
    "audio_sample_rate": "INTEGER",
    "audio_channels": "INTEGER",
    "audio_prepared_at": "DATETIME",
    "chunks": "JSON NOT NULL DEFAULT '[]'",
    "raw_segments": "JSON NOT NULL DEFAULT '[]'",
    "transcript_segments": "JSON NOT NULL DEFAULT '[]'",
    "detected_language": "VARCHAR(20)",
    "language_probability": "FLOAT",
    "chunks_completed": "INTEGER NOT NULL DEFAULT 0",
    "retry_count": "INTEGER NOT NULL DEFAULT 0",
}


def upgrade_local_schema() -> None:
    """Adiciona colunas ausentes ao banco SQLite criado por versões anteriores."""
    if "jobs" not in inspect(db.engine).get_table_names():
        return

    existing = {column["name"] for column in inspect(db.engine).get_columns("jobs")}
    missing = {name: ddl for name, ddl in SQLITE_JOB_COLUMNS.items() if name not in existing}
    indexes = {index["name"] for index in inspect(db.engine).get_indexes("jobs")}
    cache_index_missing = "ix_jobs_processing_cache_key" not in indexes
    if not missing and not cache_index_missing:
        return
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("É necessária uma migração do banco para o esquema atual.")

    with db.engine.begin() as connection:
        for name, ddl in missing.items():
            connection.exec_driver_sql(f'ALTER TABLE jobs ADD COLUMN "{name}" {ddl}')
        if cache_index_missing:
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_jobs_processing_cache_key "
                "ON jobs (processing_cache_key)"
            )
