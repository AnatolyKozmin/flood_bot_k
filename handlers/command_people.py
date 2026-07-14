from aiogram import F, Router
from aiogram.types import Message

from database.dao import ActivistsDAO
from database.engine import async_session_maker
from utils.helpers import format_activist

people_router = Router()


@people_router.message(F.text.startswith("!кто"))
async def who_cmd(message: Message):
    async with async_session_maker() as session:
        activist = await ActivistsDAO(session).get_random_activist()

    if activist is None:
        await message.answer("В базе пока нет активистов. Залей их через import_excel.py 🙂")
        return

    text_message = message.text[len("!кто"):].strip()
    await message.answer(f"{format_activist(activist)} {text_message}".strip())
