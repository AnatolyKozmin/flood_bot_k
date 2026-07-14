"""Дуэли: ответь «!дуэль» на сообщение соперника — бот случайно
выберет проигравшего и замьютит его на 10 минут.

Боту нужны права администратора с «Ограничивать участников»,
иначе Telegram не позволит выдать мьют.
"""
import html
import random
from datetime import datetime, timedelta, timezone

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import ChatPermissions, Message, User

from utils.filters import FirstWord

duel_router = Router()

MUTE_MINUTES = 10

# всё запрещено (незаданные поля Bot API считает False)
_MUTED_PERMS = ChatPermissions(can_send_messages=False)

# запасной набор «всё можно» — если у чата не оказалось дефолтных прав
_FALLBACK_UNMUTE_PERMS = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
    can_invite_users=True,
)

_IMMUNE_STATUSES = ("administrator", "creator")

# «Читы»: если соперник — этот ник, он всегда побеждает в дуэли.
_INVINCIBLE_USERNAME = "yanejettt"
_INVINCIBLE_TAUNT = "Правда думаешь что можешь победить?)"

_DUEL_INTROS = [
    "⚔️ Дуэль! {a} 🆚 {b}\nСходятся на десяти шагах... выстрел! 💥",
    "⚔️ Дуэль! {a} 🆚 {b}\nБарабан крутится, курок взведён... 🔫",
    "⚔️ Дуэль! {a} 🆚 {b}\nСекунданты разошлись, платок падает... 💥",
]


def _mention(user: User) -> str:
    return f'<a href="tg://user?id={user.id}">{html.escape(user.full_name)}</a>'


async def _is_immune(message: Message, user_id: int) -> bool:
    """Админов и создателя чата Telegram мьютить не разрешает."""
    try:
        member = await message.bot.get_chat_member(message.chat.id, user_id)
    except Exception:
        return False
    return member.status in _IMMUNE_STATUSES


@duel_router.message(FirstWord("!дуэль"))
@duel_router.message(FirstWord("дуэль"))
async def duel_cmd(message: Message):
    if message.chat.type == "private":
        await message.answer("Дуэли проходят в групповом чате 🙂")
        return

    replied = message.reply_to_message
    if not replied or not replied.from_user:
        await message.reply("Ответь «!дуэль» на сообщение соперника.")
        return

    challenger = message.from_user
    opponent = replied.from_user

    if opponent.is_bot:
        await message.reply("Ты норм ?")
        return
    if opponent.id == challenger.id:
        await message.reply("4:20 ты в игре ?")
        return

    intro = random.choice(_DUEL_INTROS).format(
        a=_mention(challenger), b=_mention(opponent)
    )

    if (opponent.username or "").casefold() == _INVINCIBLE_USERNAME:
        loser, winner = challenger, opponent
        intro += f"\n\n{_mention(opponent)}: «{_INVINCIBLE_TAUNT}»"
    else:
        loser, winner = random.choice([(challenger, opponent), (opponent, challenger)])

    if await _is_immune(message, loser.id):
        await message.answer(
            f"{intro}\n\nПроигрывает {_mention(loser)}... но он админ) \n\n"
            f"Как думаешь, останешься организатором дальше?)",
            parse_mode="HTML",
        )
        return

    until = datetime.now(timezone.utc) + timedelta(minutes=MUTE_MINUTES)
    try:
        await message.bot.restrict_chat_member(
            message.chat.id, loser.id, permissions=_MUTED_PERMS, until_date=until
        )
    except TelegramBadRequest:
        await message.answer(
            "Не получилось выдать мьют 😔 Проверь, что я админ чата "
            "с правом «Ограничивать участников»."
        )
        return

    await message.answer(
        f"{intro}\n\n🏆 Побеждает {_mention(winner)}!\n"
        f"🤐 {_mention(loser)} молчит {MUTE_MINUTES} минут.\n"
        f"Вернуть голос досрочно: <code>!анмут</code> (реплаем на его сообщение), но пусть лучше подумает",
        parse_mode="HTML",
    )


@duel_router.message(FirstWord("!анмут"))
async def unmute_cmd(message: Message):
    if message.chat.type == "private":
        await message.answer("Эта команда работает в групповом чате 🙂")
        return

    replied = message.reply_to_message
    if not replied or not replied.from_user or replied.from_user.is_bot:
        await message.reply("Ответь «!анмут» на сообщение того, кому нужно вернуть голос.")
        return

    target = replied.from_user
    try:
        chat = await message.bot.get_chat(message.chat.id)
        perms = chat.permissions or _FALLBACK_UNMUTE_PERMS
        await message.bot.restrict_chat_member(
            message.chat.id, target.id, permissions=perms
        )
    except TelegramBadRequest:
        await message.answer(
            "Не получилось снять мьют 😔 Проверь, что я админ чата "
            "с правом «Ограничивать участников»."
        )
        return

    await message.answer(
        f"🔊 {_mention(target)} снова может говорить!", parse_mode="HTML"
    )
