"""Хранилище на SQLite: админы, обращения, сообщения."""
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins (
    user_id   INTEGER PRIMARY KEY,
    name      TEXT,
    added_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,  -- ticket-дд:мм:гг-чч:мм
    user_id     INTEGER NOT NULL,
    user_name   TEXT NOT NULL,
    username    TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status, updated_at);
-- У пользователя может быть только одно открытое обращение.
CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_open ON tickets(user_id) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id),
    sender      TEXT NOT NULL CHECK (sender IN ('user', 'admin')),
    admin_id    INTEGER,
    text        TEXT,
    media_type  TEXT,
    file_id     TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_ticket ON messages(ticket_id, id);

-- Сообщения бота в чатах админов: по ним определяется, на какое обращение
-- отвечает админ, и с них снимаются кнопки при закрытии.
CREATE TABLE IF NOT EXISTS notifications (
    chat_id      INTEGER NOT NULL,
    message_id   INTEGER NOT NULL,
    ticket_id    INTEGER NOT NULL REFERENCES tickets(id),
    has_buttons  INTEGER NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_notifications_ticket ON notifications(ticket_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _contains(haystack: str | None, needle: str) -> bool:
    """Поиск без учёта регистра: встроенный LIKE не умеет этого для кириллицы."""
    return haystack is not None and needle in haystack.casefold()


class Database:
    def __init__(self, path: Path, timezone: ZoneInfo):
        self._path = path
        self._timezone = timezone
        self._conn: aiosqlite.Connection

    async def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.create_function("contains", 2, _contains)
        await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.executescript(SCHEMA)

    async def close(self) -> None:
        await self._conn.close()

    async def _all(self, sql: str, *params: Any) -> list[dict]:
        async with self._conn.execute(sql, params) as cursor:
            return [dict(row) for row in await cursor.fetchall()]

    async def _one(self, sql: str, *params: Any) -> dict | None:
        async with self._conn.execute(sql, params) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def _write(self, sql: str, *params: Any) -> int:
        """Выполняет запрос и возвращает число изменённых строк."""
        async with self._conn.execute(sql, params) as cursor:
            changed = cursor.rowcount
        await self._conn.commit()
        return changed

    # --- Админы ---

    async def list_admins(self) -> list[dict]:
        return await self._all("SELECT * FROM admins ORDER BY added_at, user_id")

    async def add_admin(self, user_id: int, name: str | None) -> bool:
        return await self._write(
            "INSERT OR IGNORE INTO admins (user_id, name, added_at) VALUES (?, ?, ?)", user_id, name, _now()
        ) > 0

    async def remove_admin(self, user_id: int) -> bool:
        return await self._write("DELETE FROM admins WHERE user_id = ?", user_id) > 0

    # --- Обращения ---

    async def get_ticket(self, ticket_id: int) -> dict | None:
        return await self._one("SELECT * FROM tickets WHERE id = ?", ticket_id)

    async def get_open_ticket(self, user_id: int) -> dict | None:
        return await self._one("SELECT * FROM tickets WHERE user_id = ? AND status = 'open'", user_id)

    async def get_or_create_ticket(self, user_id: int, user_name: str, username: str | None) -> tuple[dict, bool]:
        """Возвращает открытое обращение пользователя и признак того, что оно создано сейчас."""
        now = _now()
        base_name = datetime.now(self._timezone).strftime("ticket-%d:%m:%y-%H:%M")
        name, number = base_name, 1
        while True:
            created = await self._write(
                "INSERT INTO tickets (name, user_id, user_name, username, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                name, user_id, user_name, username, now, now,
            ) > 0
            ticket = await self.get_open_ticket(user_id)
            if ticket:
                break
            # Название занято: в ту же минуту создано другое обращение.
            number += 1
            name = f"{base_name}-{number}"
        if not created:
            await self._write(
                "UPDATE tickets SET user_name = ?, username = ? WHERE id = ?", user_name, username, ticket["id"]
            )
            ticket |= {"user_name": user_name, "username": username}
        return ticket, created

    async def set_status(self, ticket_id: int, status: str) -> bool:
        """Возвращает False, если обращение уже в этом статусе."""
        return await self._write(
            "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ? AND status != ?",
            status, _now(), ticket_id, status,
        ) > 0

    async def list_tickets(self, status: str | None, limit: int, query: str = "") -> list[dict]:
        where, params = ["1"], []
        if status:
            where.append("t.status = ?")
            params.append(status)
        query = query.strip().lstrip("@").casefold()
        if query:
            where.append(
                "(contains(t.user_name, ?) OR contains(t.username, ?)"
                " OR contains(t.name, ?) OR CAST(t.user_id AS TEXT) = ?"
                " OR EXISTS (SELECT 1 FROM messages m WHERE m.ticket_id = t.id AND contains(m.text, ?)))"
            )
            params += [query] * 5
        return await self._all(
            f"""
            SELECT t.*, last.sender AS last_sender, last.text AS last_text, last.media_type AS last_media
            FROM tickets t
            LEFT JOIN messages last ON last.id = (SELECT MAX(id) FROM messages WHERE ticket_id = t.id)
            WHERE {" AND ".join(where)}
            ORDER BY t.updated_at DESC, t.id DESC
            LIMIT ?
            """,
            *params, limit,
        )

    async def stats(self) -> dict:
        return await self._one(
            """
            SELECT COALESCE(SUM(t.status = 'open'), 0) AS open,
                   COALESCE(SUM(t.status = 'closed'), 0) AS closed,
                   COALESCE(SUM(t.status = 'open' AND last.sender = 'user'), 0) AS waiting
            FROM tickets t
            LEFT JOIN messages last ON last.id = (SELECT MAX(id) FROM messages WHERE ticket_id = t.id)
            """
        )

    # --- Сообщения ---

    async def add_message(self, ticket_id: int, sender: str, text: str | None, media_type: str | None,
                          file_id: str | None, admin_id: int | None = None) -> None:
        now = _now()
        await self._write(
            "INSERT INTO messages (ticket_id, sender, admin_id, text, media_type, file_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ticket_id, sender, admin_id, text, media_type, file_id, now,
        )
        await self._write("UPDATE tickets SET updated_at = ? WHERE id = ?", now, ticket_id)

    async def get_messages(self, ticket_id: int) -> list[dict]:
        return await self._all(
            "SELECT m.*, a.name AS admin_name FROM messages m LEFT JOIN admins a ON a.user_id = m.admin_id "
            "WHERE m.ticket_id = ? ORDER BY m.id",
            ticket_id,
        )

    async def get_message(self, message_id: int) -> dict | None:
        return await self._one("SELECT * FROM messages WHERE id = ?", message_id)

    # --- Уведомления админов ---

    async def add_notification(self, chat_id: int, message_id: int, ticket_id: int, has_buttons: bool) -> None:
        await self._write(
            "INSERT OR REPLACE INTO notifications (chat_id, message_id, ticket_id, has_buttons) VALUES (?, ?, ?, ?)",
            chat_id, message_id, ticket_id, has_buttons,
        )

    async def find_notification_ticket(self, chat_id: int, message_id: int) -> int | None:
        row = await self._one(
            "SELECT ticket_id FROM notifications WHERE chat_id = ? AND message_id = ?", chat_id, message_id
        )
        return row["ticket_id"] if row else None

    async def pop_buttons(self, ticket_id: int) -> list[dict]:
        """Возвращает уведомления с кнопками и отмечает, что кнопок на них больше нет."""
        rows = await self._all(
            "SELECT chat_id, message_id FROM notifications WHERE ticket_id = ? AND has_buttons = 1", ticket_id
        )
        await self._write("UPDATE notifications SET has_buttons = 0 WHERE ticket_id = ?", ticket_id)
        return rows
