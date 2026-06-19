import redis
from rq import Queue

from app.config import settings

# Connection to Redis. Created once at module load, reused across all requests.
redis_conn = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
)

# Queue handle. The name "ocr" must match what the worker listens on
# (see worker/app/worker.py: Queue("ocr", ...))
ocr_queue = Queue("ocr", connection=redis_conn)
