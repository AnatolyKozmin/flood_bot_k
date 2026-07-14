import random

from aiogram import F, Router
from aiogram.types import Message

random_router = Router()


@random_router.message(F.text.startswith("!вероятность"))
async def probability_cmd(message: Message):
    event = message.text[len("!вероятность"):].strip()
    percent = random.randint(1, 100)
    if event:
        await message.reply(f"{event} с вероятностью {percent}%")
    else:
        await message.reply(f"Вероятность: {percent}%")


@random_router.message(F.text.startswith("!подскажи"))
async def advice_cmd(message: Message):
    variants = ["Да", "Нет", "Забей да по братски"]
    await message.reply(random.choice(variants))
