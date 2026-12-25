"""Настройки из переменных окружения и файла .env."""
import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    bot_token: str
    superadmin_ids: frozenset[int]
    support_name: str
    timezone: ZoneInfo
    webapp_url: str | None
    db_path: Path
    web_host: str
    web_port: int
    rate_limit_messages: int
    rate_limit_window: int


def _get(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _positive_int(name: str, default: str) -> int:
    value = _get(name, default)
    if not value.isdecimal() or int(value) == 0:
        raise ConfigError(f"{name} должно быть целым числом больше нуля, а указано: {value}")
    return int(value)


def _ids(name: str) -> frozenset[int]:
    parts = [part.strip() for part in _get(name).split(",") if part.strip()]
    if not parts:
        raise ConfigError(f"не заполнено {name} — укажите свой Telegram ID (узнать: @userinfobot)")
    for part in parts:
        if not part.isdecimal():
            raise ConfigError(f"{name}: «{part}» — не числовой Telegram ID")
    return frozenset(map(int, parts))


def _timezone() -> ZoneInfo:
    name = _get("TIMEZONE", "Europe/Moscow")
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        raise ConfigError(f"TIMEZONE: неизвестный часовой пояс «{name}», пример: Europe/Moscow") from None


def _webapp_url() -> str | None:
    url = _get("WEBAPP_URL")
    domain = _get("WEBAPP_DOMAIN")
    if not url and domain:
        url = f"https://{domain}"
    if not url:
        return None
    if not url.startswith("https://"):
        raise ConfigError("WEBAPP_URL должен начинаться с https:// — иначе Telegram не откроет панель")
    return url.rstrip("/") + "/"


def load_config() -> Config:
    load_dotenv()
    token = _get("BOT_TOKEN")
    if not token:
        raise ConfigError("не заполнено BOT_TOKEN — получите токен у @BotFather")
    return Config(
        bot_token=token,
        superadmin_ids=_ids("SUPERADMIN_IDS"),
        support_name=_get("SUPPORT_NAME"),
        timezone=_timezone(),
        webapp_url=_webapp_url(),
        db_path=Path(_get("DATA_DIR", "data")) / "support.db",
        web_host=_get("WEB_HOST", "127.0.0.1"),
        web_port=_positive_int("WEB_PORT", "8080"),
        rate_limit_messages=_positive_int("RATE_LIMIT_MESSAGES", "5"),
        rate_limit_window=_positive_int("RATE_LIMIT_WINDOW", "30"),
    )
