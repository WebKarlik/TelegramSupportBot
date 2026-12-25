"""Сообщения пользователей."""
from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message, ReplyKeyboardRemove

from ..content import extract_content
from ..ratelimit import RateLimiter, Verdict
from ..service import SupportService

router = Router(name="user")
router.message.filter(F.chat.type == "private")


@router.message(CommandStart())
async def start(message: Message, service: SupportService):
    title = f"👋 Поддержка {service.config.support_name}".rstrip()
    await message.answer(
        f"{title}\n\n"
        "Опишите ваш вопрос одним или несколькими сообщениями. Можно приложить фото, видео или файл.\n"
        "Ответ придёт в этот чат.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message):
    await message.answer("Просто опишите ваш вопрос обычным сообщением 🙂")


@router.message()
async def user_message(message: Message, service: SupportService, limiter: RateLimiter):
    verdict = limiter.check(message.from_user.id, message.media_group_id)
    if verdict is Verdict.WARN:
        await message.answer("⏳ Слишком много сообщений подряд. Подождите немного и напишите снова.")
    if verdict is not Verdict.ALLOW:
        return

    content = extract_content(message)
    if content is None:
        await message.answer("⚠️ Такие сообщения не поддерживаются. Отправьте текст, фото, видео или файл.")
        return
    created = await service.accept(message, message.from_user, content)
    if created:
        await message.answer(
            "✅ Сообщение отправлено в поддержку.\n"
            "Если хотите что-то добавить, просто напишите ещё."
        )
