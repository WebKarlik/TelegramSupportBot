from aiogram import Router

from . import admin, superadmin, user


def create_router() -> Router:
    router = Router()
    # Порядок важен: от больших прав к меньшим.
    router.include_routers(superadmin.router, admin.router, user.router)
    return router
