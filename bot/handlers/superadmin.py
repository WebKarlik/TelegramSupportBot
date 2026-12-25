"""Управление админами."""
import re

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    TelegramObject,
)

from ..interface import button, keyboard
from ..service import SupportError, SupportService, full_name

PICK_ADMIN = 1
CANCEL = "Отмена"
TELEGRAM_ID = re.compile(r"[0-9]{1,15}")


def is_superadmin(event: TelegramObject, service: SupportService) -> bool:
    return event.from_user is not None and service.is_superadmin(event.from_user.id)


router = Router(name="superadmin")
router.message.filter(F.chat.type == "private", is_superadmin)
router.callback_query.filter(is_superadmin)


async def admins_view(service: SupportService) -> tuple[str, InlineKeyboardMarkup | None]:
    admins = await service.db.list_admins()
    lines = ["👑 Суперадмины (задаются в .env):"]
    lines += [f"• {user_id}" for user_id in sorted(service.config.superadmin_ids)]
    lines += ["", "🛠 Админы:"]
    lines += [f"• {admin['name'] or 'Без имени'} — {admin['user_id']}" for admin in admins]
    if not admins:
        lines.append("Пока никого. Добавить: /addadmin")
    rows = [
        [button(f"❌ Удалить {admin['name'] or admin['user_id']}", f"deladmin:{admin['user_id']}")]
        for admin in admins
    ]
    return "\n".join(lines), keyboard(*rows) if rows else None


async def add_and_report(message: Message, service: SupportService, user_id: int, name: str | None = None):
    try:
        name = await service.add_admin(user_id, name)
    except SupportError as error:
        await message.answer(f"ℹ️ {error}.", reply_markup=ReplyKeyboardRemove())
        return
    await message.answer(
        f"✅ {name} теперь админ.\n"
        "Чтобы получать обращения, он должен хотя бы раз нажать /start в этом боте.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(Command("admins"))
async def show_admins(message: Message, service: SupportService):
    text, markup = await admins_view(service)
    await message.answer(text, reply_markup=markup)


@router.message(Command("addadmin"))
async def add_admin(message: Message, command: CommandObject, service: SupportService, state: FSMContext):
    await state.clear()
    if command.args:
        if TELEGRAM_ID.fullmatch(command.args):
            await add_and_report(message, service, int(command.args))
        else:
            await message.answer("Нужен числовой Telegram ID, например: /addadmin 123456789")
        return
    pick = KeyboardButton(
        text="👤 Выбрать пользователя",
        request_users=KeyboardButtonRequestUsers(request_id=PICK_ADMIN, user_is_bot=False, request_name=True),
    )
    await message.answer(
        "Выберите пользователя кнопкой ниже или отправьте его ID: /addadmin 123456789",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[pick], [KeyboardButton(text=CANCEL)]], resize_keyboard=True, one_time_keyboard=True
        ),
    )


@router.message(F.users_shared.request_id == PICK_ADMIN)
async def admin_picked(message: Message, service: SupportService):
    user = message.users_shared.users[0]
    name = full_name(user.first_name, user.last_name) if user.first_name else None
    await add_and_report(message, service, user.user_id, name)


@router.message(StateFilter(None), F.text == CANCEL, ~F.reply_to_message)
async def cancel_picking(message: Message):
    await message.answer("Отменено.", reply_markup=ReplyKeyboardRemove())


@router.message(Command("deladmin"))
async def delete_admin(message: Message, command: CommandObject, service: SupportService):
    if not command.args or not TELEGRAM_ID.fullmatch(command.args):
        await message.answer("Укажите ID, например: /deladmin 123456789. Список админов: /admins")
        return
    try:
        await service.remove_admin(int(command.args))
    except SupportError as error:
        await message.answer(f"ℹ️ {error}.")
        return
    await message.answer(f"✅ Админ {command.args} удалён.")


@router.callback_query(F.data.startswith("deladmin:"))
async def delete_admin_button(call: CallbackQuery, service: SupportService):
    try:
        await service.remove_admin(int(call.data.split(":")[1]))
        await call.answer("✅ Удалён")
    except SupportError as error:
        await call.answer(f"ℹ️ {error}")
    if call.message is None:
        return
    text, markup = await admins_view(service)
    try:
        await service.bot.edit_message_text(
            text, chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=markup
        )
    except TelegramAPIError:
        pass  # сообщение не изменилось или устарело
