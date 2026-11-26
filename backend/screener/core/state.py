import json
import threading
import time
from collections import OrderedDict
from typing import Any

import redis

from screener.config import Settings


class State:
    """Use Redis for shared services. Local mode lives in one API process."""

    def __init__(self, cfg: Settings) -> None:
        self.redis: Any = None
        if cfg.runtime_mode == "compose":
            if not cfg.redis_url:
                raise ValueError("REDIS_URL is required in Compose mode")
            self.redis = redis.Redis.from_url(
                cfg.redis_url.get_secret_value(),
                decode_responses=True,
                socket_connect_timeout=cfg.health_timeout_seconds,
                socket_timeout=cfg.health_timeout_seconds,
            )
        self.entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self.lock = threading.RLock()

    def get(self, key: str) -> Any:
        if self.redis is not None:
            value = self.redis.get(key)
            return json.loads(value) if value is not None else None
        with self.lock:
            rec = self.entries.get(key)
            if rec and rec[0] > time.time():
                return rec[1]
            self.entries.pop(key, None)
            return None

    def set(self, key: str, value: Any, ttl: int) -> None:
        if self.redis is not None:
            self.redis.setex(key, ttl, json.dumps(value))
            return
        with self.lock:
            self.entries[key] = (time.time() + ttl, value)
            self.entries.move_to_end(key)
            while len(self.entries) > 10000:
                self.entries.popitem(last=False)

    def allow(self, key: str, limit: int, seconds: int) -> bool:
        window = f"rate:{key}:{int(time.time()) // seconds}"
        if self.redis is not None:
            pipe = self.redis.pipeline()
            pipe.incr(window)
            pipe.expire(window, seconds + 1)
            return bool(pipe.execute()[0] <= limit)
        with self.lock:
            count = (self.get(window) or 0) + 1
            self.set(window, count, seconds + 1)
            return count <= limit
