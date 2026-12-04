"""Inicializador de um worker RQ para a fila de transcrição."""

from redis import Redis
from rq import Queue, Worker

from app.config import Config


def main() -> None:
    connection = Redis.from_url(Config.REDIS_URL)
    queues = [Queue(Config.RQ_QUEUE_NAME, connection=connection)]
    print(
        "RQ worker settings: "
        f"queue={Config.RQ_QUEUE_NAME}, "
        f"chunk_seconds={Config.AUDIO_CHUNK_SECONDS}, "
        f"overlap_seconds={Config.AUDIO_CHUNK_OVERLAP_SECONDS}, "
        f"whisper_model={Config.WHISPER_MODEL}"
    )
    Worker(queues, connection=connection).work()


if __name__ == "__main__":
    main()
