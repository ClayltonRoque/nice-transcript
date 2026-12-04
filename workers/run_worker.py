"""Inicializador de um worker RQ para a fila de transcrição."""

from redis import Redis
from rq import Queue, Worker

from app.config import Config


def main() -> None:
    connection = Redis.from_url(Config.REDIS_URL)
    queues = [Queue(Config.RQ_QUEUE_NAME, connection=connection)]
    Worker(queues, connection=connection).work()


if __name__ == "__main__":
    main()
