"""Работа админов с обращениями в чате."""
from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, TelegramObject

from ..content import describe, send_text, shorten
from ..interface import button, keyboard
from ..service import SupportError, SupportService, user_label

LIST_LIMIT = 30
HISTORY_LIMIT = 15


def is_admin(event: TelegramObject, service: SupportService) -> bool:
    return event.from_user is not None and service.is_admin(event.from_user.id)


router = Router(name="admin")
router.message.filter(F.chat.type == "private", is_admin)
router.callback_query.filter(is_admin)


class Reply(StatesGroup):
    waiting = State()


def ticket_id_of(call: CallbackQuery) -> int:
    return int(call.data.split(":")[1])


# --- Команды ---

@router.message(CommandStart())
@router.message(Command("help"))
async def show_help(message: Message, service: SupportService):
    text = (
        "🛠 Вы администратор поддержки.\n\n"
        "Чтобы ответить пользователю:\n"
        "• нажмите «✍️ Ответить» под обращением и отправьте сообщение или\n"
        "• ответьте (reply) на уведомление об обращении.\n"
        "Можно отправлять текст, фото, видео и файлы.\n\n"
        "/tickets — открытые обращения\n"
        "/cancel — отменить начатый ответ"
    )
    if service.config.webapp_url:
        text += "\n/panel — открыть панель"
    if service.is_superadmin(message.from_user.id):
        text += (
            "\n\n👑 Управление админами:\n"
            "/admins — список\n"
            "/addadmin — добавить\n"
            "/deladmin ID — удалить"
        )
    await message.answer(text, reply_markup=ReplyKeyboardRemove())
    # До первого /start Telegram не даёт настроить админу меню и кнопку «Панель».
    await service.ui.setup_admin(message.from_user.id)


@router.message(Command("panel"))
async def show_panel(message: Message, service: SupportService):
    markup = service.ui.panel_keyboard()
    if markup:
        await message.answer("🗂 Панель поддержки", reply_markup=markup)
    else:
        await message.answer("Панель не настроена: укажите WEBAPP_DOMAIN или WEBAPP_URL в .env")


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await message.answer("Отменять нечего.")
        return
    ticket_name = (await state.get_data())["ticket_name"]
    await state.clear()
    await message.answer(f"⛔ Ответ на обращение {ticket_name} отменён.")


@router.message(Command("tickets"))
async def show_tickets(message: Message, service: SupportService):
    tickets = await service.db.list_tickets("open", LIST_LIMIT)
    if not tickets:
        await message.answer("🎉 Открытых обращений нет.")
        return
    total = (await service.db.stats())["open"]
    shown = f", показаны последние {len(tickets)}" if total > len(tickets) else ""
    lines = [f"📂 Открытые обращения: {total}{shown}", "🔴 — ждёт ответа, 🟢 — отвечено", ""]
    for ticket in tickets:
        mark = "🔴" if ticket["last_sender"] == "user" else "🟢"
        preview = shorten(describe(ticket["last_text"], ticket["last_media"]).replace("\n", " "), 50)
        lines.append(f"{mark} {ticket['name']} {shorten(ticket['user_name'], 40)}: {preview}")
    buttons = [button(ticket["name"], f"view:{ticket['id']}") for ticket in tickets]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    await send_text(service.bot, message.chat.id, "\n".join(lines), keyboard(*rows))


# --- Кнопки ---

@router.callback_query(F.data.startswith("view:"))
async def view_ticket(call: CallbackQuery, service: SupportService):
    try:
        ticket = await service.get_ticket(ticket_id_of(call))
    except SupportError as error:
        await call.answer(f"❌ {error}", show_alert=True)
        return
    await call.answer()

    is_open = ticket["status"] == "open"
    messages = await service.db.get_messages(ticket["id"])
    lines = [f"📄 Обращение {ticket['name']} ({'открыто' if is_open else 'закрыто'})", f"👤 {user_label(ticket)}", ""]
    if len(messages) > HISTORY_LIMIT:
        lines += [f"… и ещё сообщений раньше: {len(messages) - HISTORY_LIMIT}", ""]
    for item in messages[-HISTORY_LIMIT:]:
        mark = "👤" if item["sender"] == "user" else "🛠"
        lines.append(f"{mark} {shorten(describe(item['text'], item['media_type']), 700)}")

    chat_id = call.from_user.id
    ids = await send_text(
        service.bot, chat_id, "\n".join(lines), service.ui.ticket_keyboard(ticket["id"], is_open)
    )
    for message_id in ids:
        await service.db.add_notification(chat_id, message_id, ticket["id"], is_open and message_id == ids[-1])


@router.callback_query(F.data.startswith("reply:"))
async def start_reply(call: CallbackQuery, service: SupportService, state: FSMContext):
    try:
        ticket = await service.get_ticket(ticket_id_of(call))
        if ticket["status"] == "closed":
            raise SupportError("Обращение уже закрыто")
    except SupportError as error:
        await call.answer(f"❌ {error}", show_alert=True)
        return
    await state.set_state(Reply.waiting)
    await state.set_data({"ticket_id": ticket["id"], "ticket_name": ticket["name"]})
    await call.answer()
    await service.bot.send_message(
        call.from_user.id,
        f"✍️ Напишите ответ на обращение {ticket['name']}\n👤 {user_label(ticket)}\n\n/cancel — отменить",
    )


@router.callback_query(F.data.startswith("close:"))
async def close_ticket(call: CallbackQuery, service: SupportService):
    try:
        ticket = await service.close(ticket_id_of(call))
    except SupportError as error:
        await call.answer(f"❌ {error}", show_alert=True)
        return
    await call.answer(f"✅ Обращение {ticket['name']} закрыто")


@router.callback_query(F.data.startswith("reopen:"))
async def reopen_ticket(call: CallbackQuery, service: SupportService):
    ticket_id = ticket_id_of(call)
    try:
        ticket = await service.reopen(ticket_id)
    except SupportError as error:
        await call.answer(f"❌ {error}", show_alert=True)
        return
    await call.answer(f"♻️ Обращение {ticket['name']} снова открыто")
    if call.message is None:
        return
    chat_id, message_id = call.message.chat.id, call.message.message_id
    try:
        await service.bot.edit_message_reply_markup(
            chat_id=chat_id, message_id=message_id, reply_markup=service.ui.ticket_keyboard(ticket_id)
        )
    except TelegramAPIError:
        return
    await service.db.add_notification(chat_id, message_id, ticket_id, True)


# --- Ответы пользователям ---

@router.message(F.text.startswith("/"))
async def unknown_command(message: Message):
    await message.answer("Неизвестная команда, пользователю она не отправлена. Справка: /help")


# Альбом приходит несколькими сообщениями: запоминаем, к какому обращению он относится.
_albums: dict[str, int] = {}


def _remember_album(album_id: str, ticket_id: int) -> None:
    _albums[album_id] = ticket_id
    if len(_albums) > 100:
        del _albums[next(iter(_albums))]


@router.message()
async def send_reply(message: Message, service: SupportService, state: FSMContext):
    album_id = message.media_group_id
    ticket_id = _albums.get(album_id) if album_id else None
    continues_album = ticket_id is not None

    if ticket_id is None and message.reply_to_message:
        ticket_id = await service.db.find_notification_ticket(
            message.chat.id, message.reply_to_message.message_id
        )
        if ticket_id is None:
            await message.answer("🤔 Не понял, к какому обращению это относится. Ответьте на уведомление о нём.")
            return
    elif ticket_id is None and await state.get_state() == Reply.waiting:
        ticket_id = (await state.get_data())["ticket_id"]
        if album_id:
            _remember_album(album_id, ticket_id)
        await state.clear()

    if ticket_id is None:
        await message.answer(
            "Чтобы ответить пользователю, нажмите «✍️ Ответить» под обращением "
            "или ответьте (reply) на уведомление. Список обращений: /tickets"
        )
        return
    if album_id and not continues_album:
        _remember_album(album_id, ticket_id)

    try:
        ticket = await service.reply(ticket_id, message.from_user.id, message)
    except SupportError as error:
        await message.answer(f"❌ Ответ не отправлен. {error}.")
        return
    if continues_album:
        return
    sent = await message.answer(
        f"✅ Ответ на обращение {ticket['name']} отправлен.",
        reply_markup=keyboard([button("✅ Закрыть обращение", f"close:{ticket_id}")]),
    )
    await service.db.add_notification(message.chat.id, sent.message_id, ticket_id, True)
