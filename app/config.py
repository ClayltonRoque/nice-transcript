"""Configurações carregadas do ambiente."""

import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    """Configuração base da aplicação."""

    APP_ENV = os.getenv("APP_ENV", "development")
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(250 * 1024 * 1024)))
    MAX_MEDIA_DURATION_SECONDS = int(os.getenv("MAX_MEDIA_DURATION_SECONDS", "7200"))
    UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", "sqlite:///nice_transcript.sqlite3"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    RQ_QUEUE_NAME = os.getenv("RQ_QUEUE_NAME", "transcription")
    RQ_JOB_TIMEOUT_SECONDS = int(os.getenv("RQ_JOB_TIMEOUT_SECONDS", "7200"))
    MAX_JOB_RETRIES = int(os.getenv("MAX_JOB_RETRIES", "2"))
    AUDIO_CHUNK_SECONDS = int(os.getenv("AUDIO_CHUNK_SECONDS", "45"))
    AUDIO_CHUNK_OVERLAP_SECONDS = int(os.getenv("AUDIO_CHUNK_OVERLAP_SECONDS", "2"))
    SILERO_VAD_PADDING_SECONDS = float(os.getenv("SILERO_VAD_PADDING_SECONDS", "0.5"))
    SILERO_VAD_THRESHOLD = float(os.getenv("SILERO_VAD_THRESHOLD", "0.5"))
    SILERO_VAD_MIN_SPEECH_MS = int(os.getenv("SILERO_VAD_MIN_SPEECH_MS", "250"))
    SILERO_VAD_MIN_SILENCE_MS = int(os.getenv("SILERO_VAD_MIN_SILENCE_MS", "500"))
    MUSIC_VAD_THRESHOLD = float(os.getenv("MUSIC_VAD_THRESHOLD", "0.5"))
    MUSIC_VAD_PADDING_SECONDS = float(os.getenv("MUSIC_VAD_PADDING_SECONDS", "1"))
    MUSIC_VAD_DEVICE = os.getenv("MUSIC_VAD_DEVICE", "cpu")
    WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
    WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
    WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    WHISPER_BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
    WHISPER_DOWNLOAD_ROOT = os.getenv("WHISPER_DOWNLOAD_ROOT", "models_cache")
    QWEN3_MODEL_1_7B = os.getenv(
        "QWEN3_MODEL_1_7B", os.getenv("QWEN3_MODEL", "Qwen/Qwen3-ASR-1.7B")
    )
    QWEN3_MODEL_0_6B = os.getenv("QWEN3_MODEL_0_6B", "Qwen/Qwen3-ASR-0.6B")
    QWEN3_MODEL = QWEN3_MODEL_1_7B
    QWEN3_ALIGNER_MODEL = os.getenv("QWEN3_ALIGNER_MODEL", "Qwen/Qwen3-ForcedAligner-0.6B")
    QWEN3_DEVICE = os.getenv("QWEN3_DEVICE", "cpu")
    QWEN3_DTYPE = os.getenv("QWEN3_DTYPE", "bfloat16")
    QWEN3_MAX_INFERENCE_BATCH_SIZE = int(os.getenv("QWEN3_MAX_INFERENCE_BATCH_SIZE", "1"))
    QWEN3_MAX_NEW_TOKENS = int(os.getenv("QWEN3_MAX_NEW_TOKENS", "512"))
    DEMUCS_MODEL = os.getenv("DEMUCS_MODEL", "htdemucs")
    DEMUCS_DEVICE = os.getenv("DEMUCS_DEVICE", "cpu")
