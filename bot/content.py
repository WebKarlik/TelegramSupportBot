"""Разбор и отправка содержимого сообщений."""
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, Message

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024

# Порядок важен: у GIF заполнено и поле document.
MEDIA_LABELS = {
    "photo": "фото",
    "animation": "GIF",
    "video": "видео",
    "video_note": "видеосообщение",
    "voice": "голосовое",
    "audio": "аудио",
    "sticker": "стикер",
    "document": "файл",
}
WITHOUT_CAPTION = {"video_note", "sticker"}


@dataclass(frozen=True)
class Content:
    text: str | None
    media_type: str | None = None
    file_id: str | None = None


def extract_content(message: Message) -> Content | None:
    """Содержимое сообщения или None, если такой тип не поддерживается."""
    for media_type in MEDIA_LABELS:
        media = getattr(message, media_type)
        if media:
            file = media[-1] if media_type == "photo" else media
            return Content(message.caption, media_type, file.file_id)
    return Content(message.text) if message.text else None


def describe(text: str | None, media_type: str | None) -> str:
    """Сообщение одной строкой: [фото] подпись."""
    label = f"[{MEDIA_LABELS.get(media_type, media_type)}]" if media_type else ""
    return f"{label} {text or ''}".strip()


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _length(text: str) -> int:
    """Длина в единицах UTF-16: так её считает Telegram."""
    return len(text.encode("utf-16-le")) // 2


def split_text(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    chunks, current, size = [], [], 0
    for char in text:
        width = _length(char)
        if size + width > limit:
            chunks.append("".join(current))
            current, size = [], 0
        current.append(char)
        size += width
    chunks.append("".join(current))
    return [chunk for chunk in chunks if chunk.strip()]


async def send_text(bot: Bot, chat_id: int, text: str, keyboard: InlineKeyboardMarkup | None = None) -> list[int]:
    """Отправляет текст любой длины; кнопки — под последней частью. Возвращает ID сообщений."""
    chunks = split_text(text)
    ids = []
    for number, chunk in enumerate(chunks, 1):
        sent = await bot.send_message(chat_id, chunk, reply_markup=keyboard if number == len(chunks) else None)
        ids.append(sent.message_id)
    return ids


async def forward(bot: Bot, chat_id: int, source: Message, content: Content, header: str,
                  keyboard: InlineKeyboardMarkup | None = None) -> tuple[list[int], int]:
    """Пересылает сообщение от имени бота, добавляя заголовок.

    Возвращает ID всех отправленных сообщений и ID того, под которым кнопки.
    """
    text = f"{header}\n\n{content.text}" if content.text else header
    if not content.media_type:
        ids = await send_text(bot, chat_id, text, keyboard)
        return ids, ids[-1]

    if content.media_type not in WITHOUT_CAPTION and _length(text) <= CAPTION_LIMIT:
        copy = await bot.copy_message(
            chat_id, source.chat.id, source.message_id, caption=text, reply_markup=keyboard
        )
        return [copy.message_id], copy.message_id

    # Подпись невозможна или не помещается: заголовок отдельно, вложение — как есть.
    ids = await send_text(bot, chat_id, header, keyboard)
    copy = await bot.copy_message(chat_id, source.chat.id, source.message_id)
    return [*ids, copy.message_id], ids[-1]
