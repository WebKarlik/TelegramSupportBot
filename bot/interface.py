"""Кнопки и меню бота."""
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonDefault,
    MenuButtonWebApp,
    WebAppInfo,
)

from .config import Config

log = logging.getLogger(__name__)


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def keyboard(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


class Interface:
    def __init__(self, bot: Bot, config: Config):
        self._bot = bot
        self._url = config.webapp_url
        self._superadmins = config.superadmin_ids

    def panel_keyboard(self) -> InlineKeyboardMarkup | None:
        if not self._url:
            return None
        return keyboard([InlineKeyboardButton(text="🗂 Открыть панель", web_app=WebAppInfo(url=self._url))])

    def ticket_keyboard(self, ticket_id: int, is_open: bool = True) -> InlineKeyboardMarkup:
        if is_open:
            rows = [[button("✍️ Ответить", f"reply:{ticket_id}"), button("✅ Закрыть", f"close:{ticket_id}")]]
        else:
            rows = [[button("♻️ Открыть заново", f"reopen:{ticket_id}")]]
        if self._url:
            url = f"{self._url}?ticket={ticket_id}"
            rows.append([InlineKeyboardButton(text="🗂 Открыть в панели", web_app=WebAppInfo(url=url))])
        return keyboard(*rows)

    async def setup_default(self) -> None:
        try:
            await self._bot.set_my_commands([BotCommand(command="start", description="Написать в поддержку")])
        except TelegramAPIError as error:
            log.warning("Не удалось настроить меню бота: %s", error)

    async def setup_admin(self, user_id: int) -> None:
        commands = {"tickets": "Открытые обращения", "cancel": "Отменить ответ", "help": "Справка"}
        if self._url:
            commands["panel"] = "Открыть панель"
        if user_id in self._superadmins:
            commands |= {"admins": "Список админов", "addadmin": "Добавить админа"}
        try:
            await self._bot.set_my_commands(
                [BotCommand(command=name, description=text) for name, text in commands.items()],
                scope=BotCommandScopeChat(chat_id=user_id),
            )
            menu = (
                MenuButtonWebApp(text="Панель", web_app=WebAppInfo(url=self._url))
                if self._url else MenuButtonDefault()
            )
            await self._bot.set_chat_menu_button(chat_id=user_id, menu_button=menu)
        except TelegramAPIError as error:
            log.info("Не удалось настроить меню админа %s (он запускал бота?): %s", user_id, error)

    async def reset_admin(self, user_id: int) -> None:
        try:
            await self._bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=user_id))
            await self._bot.set_chat_menu_button(chat_id=user_id, menu_button=MenuButtonDefault())
        except TelegramAPIError as error:
            log.info("Не удалось сбросить меню %s: %s", user_id, error)
