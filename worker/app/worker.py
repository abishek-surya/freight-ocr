import logging
import time
import redis
from rq import Queue, SimpleWorker
from app.config import settings
from app.jobs import get_ocr

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main():
    logger.info("Worker starting up...")
    redis_conn = redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
    )
    for attempt in range(30):
        try:
            redis_conn.ping()
            logger.info("Connected to Redis.")
            break
        except redis.ConnectionError:
            logger.info("Redis not ready, retrying in 1s... (%d/30)", attempt + 1)
            time.sleep(1)
    else:
        raise RuntimeError("Could not connect to Redis after 30s")

    # Pre-warm models in this process before accepting any jobs
    logger.info("Pre-warming OCR models...")
    get_ocr()
    logger.info("OCR models ready.")

    queue = Queue("ocr", connection=redis_conn)
    # SimpleWorker disables forking so the pre-warmed models stay in memory
    worker = SimpleWorker([queue], connection=redis_conn)
    logger.info("Worker listening on queue: ocr")
    worker.work()


if __name__ == "__main__":
    main()
