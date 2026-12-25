"""Логика поддержки, общая для чата и веб-панели."""
import logging
import sqlite3

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import Message, User

from .config import Config
from .content import Content, extract_content, forward, send_text
from .database import Database
from .interface import Interface

log = logging.getLogger(__name__)


class SupportError(Exception):
    """Ошибка, текст которой можно показать админу."""


class NotFound(SupportError):
    pass


def full_name(first_name: str | None, last_name: str | None) -> str:
    return " ".join(part for part in (first_name, last_name) if part) or "Без имени"


def user_label(ticket: dict) -> str:
    username = f" (@{ticket['username']})" if ticket["username"] else ""
    return f"{ticket['user_name']}{username} · ID {ticket['user_id']}"


class SupportService:
    def __init__(self, bot: Bot, db: Database, config: Config):
        self.bot = bot
        self.db = db
        self.config = config
        self.ui = Interface(bot, config)
        self._admins: set[int] = set()

    async def start(self) -> None:
        self._admins = {admin["user_id"] for admin in await self.db.list_admins()}
        await self.ui.setup_default()
        for admin_id in self.staff:
            await self.ui.setup_admin(admin_id)

    # --- Роли ---

    @property
    def staff(self) -> set[int]:
        return self._admins | self.config.superadmin_ids

    def is_superadmin(self, user_id: int) -> bool:
        return user_id in self.config.superadmin_ids

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.staff

    async def add_admin(self, user_id: int, name: str | None = None) -> str:
        """Добавляет админа и возвращает его имя."""
        if self.is_admin(user_id):
            raise SupportError("Этот пользователь уже админ")
        if not name:
            try:
                chat = await self.bot.get_chat(user_id)
                name = full_name(chat.first_name, chat.last_name)
            except TelegramAPIError:
                name = None  # пользователь ещё не запускал бота
        await self.db.add_admin(user_id, name)
        self._admins.add(user_id)
        await self.ui.setup_admin(user_id)
        try:
            await self.bot.send_message(
                user_id,
                "🎉 Вас назначили администратором поддержки.\n"
                "Новые обращения будут приходить сюда. Справка: /help",
                reply_markup=self.ui.panel_keyboard(),
            )
        except TelegramAPIError as error:
            log.info("Не удалось уведомить нового админа %s: %s", user_id, error)
        return name or str(user_id)

    async def remove_admin(self, user_id: int) -> None:
        if not await self.db.remove_admin(user_id):
            raise NotFound("Такого админа нет")
        self._admins.discard(user_id)
        if not self.is_admin(user_id):
            await self.ui.reset_admin(user_id)

    # --- Обращения ---

    async def get_ticket(self, ticket_id: int) -> dict:
        ticket = await self.db.get_ticket(ticket_id)
        if not ticket:
            raise NotFound("Обращение не найдено")
        return ticket

    async def accept(self, message: Message, user: User, content: Content) -> bool:
        """Сохраняет сообщение пользователя и рассылает его админам. Возвращает True, если обращение новое."""
        ticket, created = await self.db.get_or_create_ticket(
            user.id, full_name(user.first_name, user.last_name), user.username
        )
        await self.db.add_message(ticket["id"], "user", content.text, content.media_type, content.file_id)

        title = "📩 Новое обращение" if created else "📨 Новое сообщение в обращении"
        header = f"{title} {ticket['name']}\n👤 {user_label(ticket)}"
        keyboard = self.ui.ticket_keyboard(ticket["id"])
        for admin_id in self.staff:
            try:
                ids, with_buttons = await forward(self.bot, admin_id, message, content, header, keyboard)
            except TelegramAPIError as error:
                log.warning("Обращение %s не доставлено админу %s: %s", ticket["name"], admin_id, error)
                continue
            for message_id in ids:
                await self.db.add_notification(admin_id, message_id, ticket["id"], message_id == with_buttons)
        return created

    async def reply(self, ticket_id: int, admin_id: int, answer: Message | str) -> dict:
        """Отправляет пользователю ответ: сообщение админа из чата или текст из панели.

        Возвращает обращение.
        """
        ticket = await self.get_ticket(ticket_id)
        if ticket["status"] == "closed":
            raise SupportError("Обращение уже закрыто")

        name = self.config.support_name
        header = f"💬 Ответ поддержки {name}".rstrip() + ":"
        try:
            if isinstance(answer, str):
                content = Content(answer)
                await send_text(self.bot, ticket["user_id"], f"{header}\n\n{answer}")
            else:
                content = extract_content(answer)
                if content is None:
                    raise SupportError("Такой тип сообщений не поддерживается")
                await forward(self.bot, ticket["user_id"], answer, content, header)
        except TelegramForbiddenError:
            raise SupportError("Пользователь заблокировал бота") from None
        except TelegramAPIError as error:
            log.warning("Ответ в обращение %s не доставлен: %s", ticket["name"], error)
            raise SupportError("Telegram не принял сообщение, попробуйте ещё раз") from None
        await self.db.add_message(
            ticket_id, "admin", content.text, content.media_type, content.file_id, admin_id
        )
        return ticket

    async def close(self, ticket_id: int) -> dict:
        ticket = await self.get_ticket(ticket_id)
        if not await self.db.set_status(ticket_id, "closed"):
            raise SupportError("Обращение уже закрыто")
        for notification in await self.db.pop_buttons(ticket_id):
            try:
                await self.bot.edit_message_reply_markup(**notification)
            except TelegramAPIError:
                pass  # сообщение удалено или слишком старое
        await self._notify_user(
            ticket,
            "✅ Ваше обращение закрыто.\n"
            "Если вопрос остался, просто напишите сюда — мы откроем новое.",
        )
        return ticket

    async def reopen(self, ticket_id: int) -> dict:
        ticket = await self.get_ticket(ticket_id)
        try:
            changed = await self.db.set_status(ticket_id, "open")
        except sqlite3.IntegrityError:
            raise SupportError("У пользователя уже есть другое открытое обращение") from None
        if not changed:
            raise SupportError("Обращение уже открыто")
        await self._notify_user(ticket, "♻️ Ваше обращение снова открыто.")
        return ticket

    async def _notify_user(self, ticket: dict, text: str) -> None:
        try:
            await self.bot.send_message(ticket["user_id"], text)
        except TelegramAPIError as error:
            log.info("Пользователь %s не получил уведомление: %s", ticket["user_id"], error)
