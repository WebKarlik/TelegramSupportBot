"""Ограничение частоты сообщений от пользователей."""
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto


class Verdict(Enum):
    ALLOW = auto()
    WARN = auto()  # лимит превышен впервые — стоит предупредить
    DROP = auto()


@dataclass
class _Record:
    hits: deque[float] = field(default_factory=deque)
    album_id: str | None = None
    warned: bool = False


class RateLimiter:
    def __init__(self, limit: int, window: int):
        self._limit = limit
        self._window = window
        self._records: dict[int, _Record] = {}

    def check(self, user_id: int, album_id: str | None = None) -> Verdict:
        now = time.monotonic()
        if len(self._records) > 10_000:
            self._forget_inactive(now)

        record = self._records.setdefault(user_id, _Record())
        # Альбом приходит несколькими сообщениями, но считается за одно.
        if album_id and album_id == record.album_id:
            return Verdict.ALLOW
        while record.hits and now - record.hits[0] > self._window:
            record.hits.popleft()
        if len(record.hits) >= self._limit:
            verdict = Verdict.DROP if record.warned else Verdict.WARN
            record.warned = True
            return verdict
        record.hits.append(now)
        record.album_id = album_id
        record.warned = False
        return Verdict.ALLOW

    def _forget_inactive(self, now: float) -> None:
        self._records = {
            user_id: record for user_id, record in self._records.items()
            if record.hits and now - record.hits[-1] <= self._window
        }
