"""Веб-панель: страница и API.

Каждый запрос к API содержит initData — данные пользователя, подписанные Telegram.
Подпись проверяется токеном бота, доступ есть только у админов.
"""
import asyncio
import logging
import mimetypes
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from aiogram.utils.web_app import safe_parse_webapp_init_data
from aiohttp import ClientError, web

from .service import NotFound, SupportError, SupportService

log = logging.getLogger(__name__)

PANEL_DIR = Path(__file__).parent / "panel"
SESSION_TTL = timedelta(hours=24)
REPLY_LIMIT = 4000
SERVICE = web.AppKey("service", SupportService)

HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob:; media-src blob:; connect-src 'self'; base-uri 'none'; form-action 'none'"
    ),
}
# Типы, которые панель показывает сама. Остальное отправляется админу в чат.
MEDIA_TYPES = {
    "photo": "image/jpeg",
    "sticker": "image/webp",
    "animation": "video/mp4",
    "video": "video/mp4",
    "video_note": "video/mp4",
    "voice": "audio/ogg",
    "audio": "audio/mpeg",
}

routes = web.RouteTableDef()


@web.middleware
async def api_middleware(request: web.Request, handler):
    if not request.path.startswith("/api/"):
        return await handler(request)
    try:
        request["user_id"] = authenticate(request)
        return await handler(request)
    except web.HTTPException as error:
        return web.json_response({"error": error.text or error.reason}, status=error.status)
    except NotFound as error:
        return web.json_response({"error": str(error)}, status=404)
    except SupportError as error:
        return web.json_response({"error": str(error)}, status=400)
    except Exception:
        log.exception("Ошибка API: %s %s", request.method, request.path)
        return web.json_response({"error": "Внутренняя ошибка сервера"}, status=500)


def authenticate(request: web.Request) -> int:
    service = request.app[SERVICE]
    scheme, _, init_data = request.headers.get("Authorization", "").partition(" ")
    if scheme != "tma":
        raise web.HTTPUnauthorized(text="Откройте панель из Telegram")
    try:
        data = safe_parse_webapp_init_data(service.config.bot_token, init_data)
    except ValueError:
        raise web.HTTPUnauthorized(text="Неверная подпись Telegram") from None
    if data.user is None or datetime.now(timezone.utc) - data.auth_date > SESSION_TTL:
        raise web.HTTPUnauthorized(text="Сессия устарела, откройте панель заново")
    if not service.is_admin(data.user.id):
        raise web.HTTPForbidden(text="Панель доступна только администраторам")
    return data.user.id


def require_superadmin(request: web.Request) -> SupportService:
    service = request.app[SERVICE]
    if not service.is_superadmin(request["user_id"]):
        raise web.HTTPForbidden(text="Доступно только суперадмину")
    return service


async def read_json(request: web.Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="Некорректный запрос")
    return data


def path_id(request: web.Request) -> int:
    return int(request.match_info["id"])


def ok() -> web.Response:
    return web.json_response({"ok": True})


# --- Страница ---

def panel_file(name: str):
    async def handler(_: web.Request) -> web.FileResponse:
        return web.FileResponse(PANEL_DIR / name, headers=HEADERS)
    return handler


# --- Обращения ---

@routes.get("/api/me")
async def me(request: web.Request) -> web.Response:
    service = request.app[SERVICE]
    return web.json_response({
        "user_id": request["user_id"],
        "is_superadmin": service.is_superadmin(request["user_id"]),
        "support_name": service.config.support_name,
    })


@routes.get("/api/tickets")
async def list_tickets(request: web.Request) -> web.Response:
    db = request.app[SERVICE].db
    status = request.query.get("status", "open")
    if status not in ("open", "closed", "all"):
        raise web.HTTPBadRequest(text="Некорректный статус")
    tickets = await db.list_tickets(None if status == "all" else status, 200, request.query.get("q", ""))
    return web.json_response({"tickets": tickets, "stats": await db.stats()})


@routes.get("/api/tickets/{id:[0-9]{1,15}}")
async def get_ticket(request: web.Request) -> web.Response:
    service = request.app[SERVICE]
    ticket = await service.get_ticket(path_id(request))
    messages = await service.db.get_messages(ticket["id"])
    for message in messages:
        del message["file_id"]
    return web.json_response({"ticket": ticket, "messages": messages})


@routes.post("/api/tickets/{id:[0-9]{1,15}}/reply")
async def reply(request: web.Request) -> web.Response:
    text = (await read_json(request)).get("text")
    if not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="Пустой ответ")
    if len(text) > REPLY_LIMIT:
        raise web.HTTPBadRequest(text=f"Слишком длинный ответ (максимум {REPLY_LIMIT} символов)")
    await request.app[SERVICE].reply(path_id(request), request["user_id"], text.strip())
    return ok()


@routes.post("/api/tickets/{id:[0-9]{1,15}}/close")
async def close(request: web.Request) -> web.Response:
    await request.app[SERVICE].close(path_id(request))
    return ok()


@routes.post("/api/tickets/{id:[0-9]{1,15}}/reopen")
async def reopen(request: web.Request) -> web.Response:
    await request.app[SERVICE].reopen(path_id(request))
    return ok()


# --- Вложения ---

async def get_attachment(request: web.Request) -> dict:
    message = await request.app[SERVICE].db.get_message(path_id(request))
    if not message or not message["file_id"]:
        raise NotFound("Файл не найден")
    return message


@routes.get("/api/messages/{id:[0-9]{1,15}}/file")
async def download(request: web.Request) -> web.Response:
    """Отдаёт вложение для просмотра в панели."""
    message = await get_attachment(request)
    if message["media_type"] not in MEDIA_TYPES:
        raise SupportError("Этот файл нельзя показать в панели")
    bot = request.app[SERVICE].bot
    buffer = BytesIO()
    try:
        file = await bot.get_file(message["file_id"])
        await bot.download_file(file.file_path, buffer)
    except TelegramAPIError:
        raise SupportError("Файл недоступен или больше 20 МБ") from None
    except (ClientError, asyncio.TimeoutError):
        raise SupportError("Не удалось загрузить файл из Telegram") from None
    guessed = mimetypes.guess_type(file.file_path)[0] or ""
    is_media = guessed.startswith(("image/", "video/", "audio/")) and guessed != "image/svg+xml"
    return web.Response(
        body=buffer.getvalue(),
        content_type=guessed if is_media else MEDIA_TYPES[message["media_type"]],
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )


@routes.post("/api/messages/{id:[0-9]{1,15}}/send")
async def send_to_chat(request: web.Request) -> web.Response:
    """Присылает вложение админу в чат с ботом."""
    service = request.app[SERVICE]
    message = await get_attachment(request)
    send = getattr(service.bot, f"send_{message['media_type']}")
    try:
        sent = await send(request["user_id"], message["file_id"])
    except TelegramAPIError:
        raise SupportError("Не удалось отправить файл в чат") from None
    await service.db.add_notification(sent.chat.id, sent.message_id, message["ticket_id"], False)
    return ok()


# --- Админы ---

@routes.get("/api/admins")
async def list_admins(request: web.Request) -> web.Response:
    service = require_superadmin(request)
    return web.json_response({
        "superadmins": sorted(service.config.superadmin_ids),
        "admins": await service.db.list_admins(),
    })


@routes.post("/api/admins")
async def add_admin(request: web.Request) -> web.Response:
    service = require_superadmin(request)
    data = await read_json(request)
    user_id = str(data.get("user_id", ""))
    if not user_id.isdecimal() or len(user_id) > 15:
        raise web.HTTPBadRequest(text="Введите числовой Telegram ID")
    await service.add_admin(int(user_id), str(data.get("name") or "").strip()[:100] or None)
    return ok()


@routes.delete("/api/admins/{id:[0-9]{1,15}}")
async def delete_admin(request: web.Request) -> web.Response:
    await require_superadmin(request).remove_admin(path_id(request))
    return ok()


def create_app(service: SupportService) -> web.Application:
    app = web.Application(middlewares=[api_middleware], client_max_size=64 * 1024)
    app[SERVICE] = service
    app.add_routes(routes)
    app.router.add_get("/", panel_file("index.html"))
    app.router.add_get("/app.js", panel_file("app.js"))
    app.router.add_get("/style.css", panel_file("style.css"))
    return app
