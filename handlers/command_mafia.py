"""Мафия для группового чата.

Схема партии:
  !мафия → лобби с кнопкой «Присоединиться» (60 сек или кнопка «Начать сейчас»)
  → роли в личку → ночь (действия кнопками в ЛС) → утро с итогами
  → обсуждение → голосование кнопками в группе → казнь → снова ночь…
  до победы мафии (мафий ≥ остальных) или города (мафия выбита).

Гибридные фазы: у каждой есть таймер, но ночь и голосование завершаются
досрочно, когда все сделали ход. Механика «протухших» таймеров — через
game.phase_id (см. _schedule_timer).

Соглашение: функции _start_*/_resolve_*/_finish_*/_end_game вызываются
строго под game.lock (из колбэков или из таймера) и сами лок не берут.
"""
import asyncio
import html

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from database.dao import MafiaStatsDAO
from database.engine import async_session_maker
from utils.filters import FirstWord
from utils.mafia import (
    MIN_PLAYERS,
    ROLE_TITLES,
    MafiaGame,
    Phase,
    Player,
    Role,
    assign_roles,
    check_winner,
    day_lynch_target,
    night_actions_complete,
    night_kill_target,
)

mafia_router = Router()

REG_SECONDS = 60
NIGHT_SECONDS = 60
DISCUSS_SECONDS = 120
VOTE_SECONDS = 60

games: dict[int, MafiaGame] = {}      # chat_id -> игра
user_chat: dict[int, int] = {}        # user_id -> chat_id игры, где он участвует


# ---------------------------------------------------------------- helpers

def _mention(p: Player) -> str:
    return f'<a href="tg://user?id={p.user_id}">{html.escape(p.name)}</a>'


def _cancel_timer(game: MafiaGame) -> None:
    if game.timer_task and not game.timer_task.done():
        game.timer_task.cancel()
    game.timer_task = None


def _schedule_timer(bot: Bot, game: MafiaGame, seconds: int, on_timeout) -> None:
    """Через seconds секунд вызывает on_timeout(bot, game) под game.lock,
    если фаза к тому моменту не сменилась (сверяем phase_id)."""
    pid = game.phase_id

    async def _tick():
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            return
        async with game.lock:
            if games.get(game.chat_id) is not game or game.phase_id != pid:
                return
            await on_timeout(bot, game)

    game.timer_task = asyncio.create_task(_tick())


def _cleanup(game: MafiaGame) -> None:
    _cancel_timer(game)
    game.phase = Phase.ENDED
    game.phase_id += 1
    games.pop(game.chat_id, None)
    for uid in game.players:
        if user_chat.get(uid) == game.chat_id:
            user_chat.pop(uid, None)


async def _safe_send(bot: Bot, chat_id: int, text: str, **kwargs):
    try:
        return await bot.send_message(chat_id, text, parse_mode="HTML", **kwargs)
    except Exception:
        return None


# ---------------------------------------------------------------- лобби

def _lobby_text(game: MafiaGame) -> str:
    lines = [
        f"🎭 <b>Мафия!</b> Регистрация открыта ({REG_SECONDS} сек).",
        f"Минимум игроков: {MIN_PLAYERS}. Правила: !мафияпомощь",
        "⚠️ Роль придёт в личку — сначала нажми /start у меня в ЛС.",
        "",
    ]
    if game.players:
        lines.append(f"Записались ({len(game.players)}):")
        lines += [f"• {_mention(p)}" for p in game.players.values()]
    else:
        lines.append("Пока никого нет.")
    return "\n".join(lines)


def _lobby_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✋ Присоединиться", callback_data="mafia_join")],
        [InlineKeyboardButton(text="▶️ Начать сейчас", callback_data="mafia_begin")],
    ])


@mafia_router.message(FirstWord("!мафия"))
async def mafia_cmd(message: Message):
    if message.chat.type == "private":
        await message.answer("Мафия играется в групповом чате 🙂")
        return
    if message.chat.id in games:
        await message.answer("Игра в этом чате уже идёт. Остановить: !мафстоп")
        return

    game = MafiaGame(chat_id=message.chat.id, starter_id=message.from_user.id)
    games[game.chat_id] = game
    msg = await message.answer(
        _lobby_text(game), reply_markup=_lobby_kb(), parse_mode="HTML"
    )
    game.lobby_message_id = msg.message_id
    _schedule_timer(message.bot, game, REG_SECONDS, _registration_timeout)


@mafia_router.callback_query(F.data == "mafia_join")
async def join_cb(cb: CallbackQuery):
    game = games.get(cb.message.chat.id) if cb.message else None
    if not game:
        await cb.answer("Регистрация уже закрыта.")
        return
    uid = cb.from_user.id
    async with game.lock:
        if game.phase != Phase.REGISTRATION:
            await cb.answer("Регистрация уже закрыта.")
            return
        if uid in game.players:
            await cb.answer("Ты уже в игре 🙂")
            return
        if user_chat.get(uid, game.chat_id) != game.chat_id:
            await cb.answer("Ты уже играешь в другом чате.", show_alert=True)
            return
        # проверяем, что бот может писать игроку в личку — иначе роль не доставить
        try:
            await cb.bot.send_message(
                uid, "✅ Ты в игре! Роль пришлю сюда, когда партия начнётся."
            )
        except Exception:
            me = await cb.bot.me()
            await cb.answer(
                f"Открой личку со мной (@{me.username}), нажми /start и попробуй ещё раз.",
                show_alert=True,
            )
            return
        game.players[uid] = Player(user_id=uid, name=cb.from_user.full_name)
        user_chat[uid] = game.chat_id
        try:
            await cb.bot.edit_message_text(
                _lobby_text(game),
                chat_id=game.chat_id,
                message_id=game.lobby_message_id,
                reply_markup=_lobby_kb(),
                parse_mode="HTML",
            )
        except Exception:
            pass
    await cb.answer("Ты в игре!")


@mafia_router.callback_query(F.data == "mafia_begin")
async def begin_cb(cb: CallbackQuery):
    game = games.get(cb.message.chat.id) if cb.message else None
    if not game:
        await cb.answer("Уже не актуально.")
        return
    async with game.lock:
        if game.phase != Phase.REGISTRATION:
            await cb.answer("Игра уже началась.")
            return
        if cb.from_user.id != game.starter_id:
            await cb.answer("Начать может только тот, кто запустил набор.")
            return
        if len(game.players) < MIN_PLAYERS:
            await cb.answer(
                f"Нужно минимум {MIN_PLAYERS} игрока, сейчас {len(game.players)}.",
                show_alert=True,
            )
            return
        _cancel_timer(game)
        await _start_game(cb.bot, game)
    await cb.answer()


async def _registration_timeout(bot: Bot, game: MafiaGame):
    if len(game.players) < MIN_PLAYERS:
        await _safe_send(
            bot, game.chat_id,
            f"Не набралось {MIN_PLAYERS} игрока — мафия отменяется. 😔",
        )
        _cleanup(game)
        return
    await _start_game(bot, game)


# ---------------------------------------------------------------- старт партии

async def _start_game(bot: Bot, game: MafiaGame):
    assign_roles(game)
    mafia = game.alive_with_role(Role.MAFIA)
    mafia_names = ", ".join(html.escape(p.name) for p in mafia)

    for p in game.players.values():
        text = f"Твоя роль: <b>{ROLE_TITLES[p.role]}</b>"
        if p.role == Role.MAFIA and len(mafia) > 1:
            text += f"\nТвоя команда: {mafia_names}"
        try:
            await bot.send_message(p.user_id, text, parse_mode="HTML")
        except Exception:
            pass

    setup = f"{len(mafia)} мафия, доктор"
    if game.alive_with_role(Role.COMMISSAR):
        setup += ", комиссар"
    await _safe_send(
        bot, game.chat_id,
        f"🎬 <b>Игра началась!</b> Игроков: {len(game.players)} ({setup}).\n"
        f"Роли разосланы в личку.",
    )
    await _start_night(bot, game)


# ---------------------------------------------------------------- ночь

async def _start_night(bot: Bot, game: MafiaGame):
    game.phase = Phase.NIGHT
    game.phase_id += 1
    game.night_no += 1
    game.mafia_votes = {}
    game.doctor_choice = None
    game.commissar_done = False

    await _safe_send(
        bot, game.chat_id,
        f"🌙 <b>Ночь {game.night_no}.</b> Город засыпает... "
        f"Ночные роли, проверьте личку ({NIGHT_SECONDS} сек).",
    )

    alive = game.alive_players()
    for p in game.alive_with_role(Role.MAFIA):
        targets = [t for t in alive if t.role != Role.MAFIA]
        await _send_night_kb(bot, game, p, "kill", "🔪 Кого убиваем этой ночью?", targets)
    for p in game.alive_with_role(Role.DOCTOR):
        targets = [t for t in alive if t.user_id != game.last_healed]
        await _send_night_kb(bot, game, p, "heal", "💉 Кого лечим этой ночью?", targets)
    for p in game.alive_with_role(Role.COMMISSAR):
        targets = [t for t in alive if t.user_id != p.user_id]
        await _send_night_kb(bot, game, p, "check", "🕵️ Кого проверяем?", targets)

    _schedule_timer(bot, game, NIGHT_SECONDS, _resolve_night)


async def _send_night_kb(
    bot: Bot, game: MafiaGame, player: Player, action: str, title: str, targets: list[Player]
):
    rows = [
        [InlineKeyboardButton(
            text=t.name,
            callback_data=f"mnight:{game.chat_id}:{action}:{t.user_id}",
        )]
        for t in targets
    ]
    try:
        await bot.send_message(
            player.user_id, title,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
    except Exception:
        pass


@mafia_router.callback_query(F.data.startswith("mnight:"))
async def night_cb(cb: CallbackQuery):
    try:
        _, chat_s, action, target_s = cb.data.split(":")
        chat_id, target_id = int(chat_s), int(target_s)
    except ValueError:
        await cb.answer()
        return
    game = games.get(chat_id)
    if not game:
        await cb.answer("Игра уже закончилась.")
        return
    async with game.lock:
        if game.phase != Phase.NIGHT:
            await cb.answer("Ночь уже закончилась.")
            return
        actor = game.players.get(cb.from_user.id)
        target = game.players.get(target_id)
        if not actor or not actor.alive:
            await cb.answer("Ты не участвуешь в этой ночи 👻")
            return
        if not target or not target.alive:
            await cb.answer("Эта цель уже недоступна.")
            return

        if action == "kill" and actor.role == Role.MAFIA:
            game.mafia_votes[actor.user_id] = target_id
            note = f"🔪 Твой выбор: {target.name}"
        elif action == "heal" and actor.role == Role.DOCTOR:
            game.doctor_choice = target_id
            note = f"💉 Лечишь: {target.name}"
        elif action == "check" and actor.role == Role.COMMISSAR:
            game.commissar_done = True
            verdict = "мафия! 😈" if target.role == Role.MAFIA else "не мафия 😇"
            note = f"🕵️ {target.name} — {verdict}"
        else:
            await cb.answer("Это действие не для твоей роли.")
            return

        try:
            await cb.message.edit_text(note)
        except Exception:
            pass

        if night_actions_complete(game):
            _cancel_timer(game)
            await _resolve_night(cb.bot, game)
    await cb.answer("Ход принят.")


async def _resolve_night(bot: Bot, game: MafiaGame):
    victim_id = night_kill_target(game)
    healed_id = game.doctor_choice
    game.last_healed = healed_id

    lines = [f"☀️ <b>Утро {game.night_no}.</b> Город просыпается..."]
    if victim_id is not None and victim_id != healed_id:
        victim = game.players[victim_id]
        victim.alive = False
        lines.append(
            f"Этой ночью убили {_mention(victim)}. Это был {ROLE_TITLES[victim.role]}."
        )
    elif victim_id is not None:
        lines.append("Мафия стреляла, но доктор оказался быстрее — все живы! 💉")
    else:
        lines.append("Этой ночью обошлось без жертв.")

    winner = check_winner(game)
    if winner:
        await _safe_send(bot, game.chat_id, "\n".join(lines))
        await _end_game(bot, game, winner)
        return

    lines.append("")
    lines.append(f"Живые: {', '.join(_mention(p) for p in game.alive_players())}")
    lines.append(f"🗣 Обсуждение {DISCUSS_SECONDS // 60} мин, потом голосование.")
    await _safe_send(bot, game.chat_id, "\n".join(lines))

    game.phase = Phase.DISCUSSION
    game.phase_id += 1
    _schedule_timer(bot, game, DISCUSS_SECONDS, _start_vote)


# ---------------------------------------------------------------- день

def _vote_text(game: MafiaGame) -> str:
    return (
        f"🗳 <b>Голосование!</b> Кого казним? ({VOTE_SECONDS} сек)\n"
        f"Проголосовало: {len(game.day_votes)}/{len(game.alive_players())}"
    )


def _vote_kb(game: MafiaGame) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=p.name, callback_data=f"mvote:{p.user_id}")]
        for p in game.alive_players()
    ]
    rows.append([InlineKeyboardButton(text="🤷 Воздержаться", callback_data="mvote:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _start_vote(bot: Bot, game: MafiaGame):
    game.phase = Phase.VOTE
    game.phase_id += 1
    game.day_votes = {}
    msg = await _safe_send(
        bot, game.chat_id, _vote_text(game), reply_markup=_vote_kb(game)
    )
    game.vote_message_id = msg.message_id if msg else None
    _schedule_timer(bot, game, VOTE_SECONDS, _finish_vote)


@mafia_router.callback_query(F.data.startswith("mvote:"))
async def vote_cb(cb: CallbackQuery):
    game = games.get(cb.message.chat.id) if cb.message else None
    if not game:
        await cb.answer("Игра уже закончилась.")
        return
    try:
        target_id = int(cb.data.split(":")[1])
    except (ValueError, IndexError):
        await cb.answer()
        return
    async with game.lock:
        if game.phase != Phase.VOTE:
            await cb.answer("Голосование закрыто.")
            return
        voter = game.players.get(cb.from_user.id)
        if not voter or not voter.alive:
            await cb.answer("Мёртвые не голосуют 👻")
            return
        if target_id == 0:
            game.day_votes[voter.user_id] = None
        else:
            target = game.players.get(target_id)
            if not target or not target.alive:
                await cb.answer("Эта цель уже недоступна.")
                return
            game.day_votes[voter.user_id] = target_id

        if game.vote_message_id:
            try:
                await cb.bot.edit_message_text(
                    _vote_text(game),
                    chat_id=game.chat_id,
                    message_id=game.vote_message_id,
                    reply_markup=_vote_kb(game),
                    parse_mode="HTML",
                )
            except Exception:
                pass

        if len(game.day_votes) >= len(game.alive_players()):
            _cancel_timer(game)
            await _finish_vote(cb.bot, game)
    await cb.answer("Голос принят.")


async def _finish_vote(bot: Bot, game: MafiaGame):
    lynch_id = day_lynch_target(game)
    if lynch_id is None:
        await _safe_send(
            bot, game.chat_id,
            "Город не пришёл к единому мнению — сегодня никого не казнят.",
        )
        await _start_night(bot, game)
        return

    victim = game.players[lynch_id]
    victim.alive = False
    await _safe_send(
        bot, game.chat_id,
        f"⚖️ Город казнил {_mention(victim)}. Это был {ROLE_TITLES[victim.role]}!",
    )
    winner = check_winner(game)
    if winner:
        await _end_game(bot, game, winner)
    else:
        await _start_night(bot, game)


# ---------------------------------------------------------------- финал

async def _end_game(bot: Bot, game: MafiaGame, winner: str):
    title = "😈 Победила мафия!" if winner == "mafia" else "🎉 Победил город!"
    lines = [f"<b>{title}</b>", "", "Роли игроков:"]
    for p in game.players.values():
        status = "" if p.alive else " ☠️"
        lines.append(f"• {_mention(p)} — {ROLE_TITLES[p.role]}{status}")
    lines.append("")
    lines.append("📊 Счёт побед: !мафстат")
    await _safe_send(bot, game.chat_id, "\n".join(lines))

    try:
        results = [
            (p.user_id, p.name,
             (winner == "mafia") == (p.role == Role.MAFIA),
             p.role == Role.MAFIA)
            for p in game.players.values()
        ]
        async with async_session_maker() as session:
            await MafiaStatsDAO(session).record_game(game.chat_id, results)
    except Exception:
        pass

    _cleanup(game)


# ---------------------------------------------------------------- сервисные команды

@mafia_router.message(FirstWord("!мафстоп"))
async def mafia_stop(message: Message):
    game = games.get(message.chat.id)
    if not game:
        await message.answer("Сейчас в этом чате никто не играет.")
        return
    uid = message.from_user.id
    allowed = uid == game.starter_id
    if not allowed:
        try:
            member = await message.bot.get_chat_member(message.chat.id, uid)
            allowed = member.status in ("administrator", "creator")
        except Exception:
            allowed = False
    if not allowed:
        await message.answer("Остановить игру может её создатель или админ чата.")
        return
    async with game.lock:
        _cleanup(game)
    await message.answer("Игра остановлена. 🛑")


MAFIA_HELP_TEXT = """🎭 <b>Мафия — правила</b>

<b>Как начать:</b>
<code>!мафия</code> — открывает набор на 60 сек (минимум 4 игрока).
Жми «✋ Присоединиться». ⚠️ Перед первой игрой напиши боту в личку /start — иначе роль не придёт.
Создатель набора может стартовать раньше кнопкой «▶️ Начать сейчас».

<b>Роли</b> (приходят в личку):
🔪 <b>Мафия</b> — ночью выбирает жертву. Знает напарников. 1 мафия при 4–5 игроках, 2 при 6–10, 3 при 11+.
💉 <b>Доктор</b> — ночью лечит одного игрока (можно себя). Нельзя лечить одного и того же две ночи подряд.
🕵️ <b>Комиссар</b> (от 6 игроков) — ночью проверяет игрока и узнаёт, мафия ли он.
👨‍🌾 <b>Мирный житель</b> — днём ищет мафию и голосует.

<b>Ход игры:</b>
🌙 <b>Ночь</b> (60 сек) — ночные роли жмут кнопки в личке у бота. Если мафий несколько, жертва выбирается большинством их голосов.
☀️ <b>Утро</b> — бот объявляет, кто погиб (роль раскрывается). Если доктор угадал жертву — все живы.
🗣 <b>Обсуждение</b> (2 мин) — ищите мафию в чате.
🗳 <b>Голосование</b> (60 сек) — кнопками в группе. Казнят того, за кого строго больше всех голосов; при ничьей — никого. Мёртвые не голосуют.
Фаза заканчивается раньше, если все уже походили/проголосовали.

<b>Победа:</b>
🎉 Город — когда вся мафия выбита.
😈 Мафия — когда мафий стало не меньше, чем остальных.

<b>Команды:</b>
<code>!мафстоп</code> — остановить партию (создатель или админ)
<code>!мафстат</code> — топ игроков чата по победам"""


@mafia_router.message(FirstWord("!мафияпомощь"))
async def mafia_help_cmd(message: Message):
    await message.answer(MAFIA_HELP_TEXT, parse_mode="HTML")


@mafia_router.message(FirstWord("!мафстат"))
async def mafia_stats_cmd(message: Message):
    async with async_session_maker() as session:
        rows = await MafiaStatsDAO(session).top_for_chat(message.chat.id)
    if not rows:
        await message.answer("В этом чате ещё не сыграно ни одной партии. Начни: !мафия")
        return
    lines = ["📊 <b>Топ мафиози чата:</b>", ""]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"{i}. {html.escape(r.display_name)} — побед {r.wins}/{r.games} "
            f"(за мафию {r.wins_mafia}, за город {r.wins_city})"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


@mafia_router.message(Command("start"), F.chat.type == "private")
async def start_pm(message: Message):
    await message.answer(
        "Привет! Теперь я смогу присылать тебе роль и ночные действия в мафии.\n"
        "Возвращайся в групповой чат и жми «Присоединиться»."
    )
