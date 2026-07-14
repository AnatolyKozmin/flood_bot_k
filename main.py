import asyncio
import os

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from database.engine import close_db, init_db
from handlers.command_duel import duel_router
from handlers.command_help import help_router
from handlers.command_mafia import mafia_router
from handlers.command_people import people_router
from handlers.command_quotes import quotes_router
from handlers.command_with_random import random_router

load_dotenv()

TOKEN = os.getenv("TOKEN")
if not TOKEN:
    raise RuntimeError("Не задан TOKEN. Скопируй .env.example в .env и вставь токен от @BotFather.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

dp.include_router(help_router)
dp.include_router(people_router)
dp.include_router(random_router)
dp.include_router(quotes_router)
dp.include_router(mafia_router)
dp.include_router(duel_router)


async def main() -> None:
    await init_db()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
