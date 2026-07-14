"""Игровая логика мафии: состояние партии, роли, подсчёты.

Здесь нет aiogram — только чистые данные и функции, их легко тестировать.
Вся работа с Telegram живёт в handlers/command_mafia.py.
"""
from __future__ import annotations

import asyncio
import random
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum

MIN_PLAYERS = 4


class Role(str, Enum):
    MAFIA = "mafia"
    DOCTOR = "doctor"
    COMMISSAR = "commissar"
    CIVILIAN = "civilian"


ROLE_TITLES: dict[Role, str] = {
    Role.MAFIA: "🔪 Мафия",
    Role.DOCTOR: "💉 Доктор",
    Role.COMMISSAR: "🕵️ Комиссар",
    Role.CIVILIAN: "👨‍🌾 Мирный житель",
}


class Phase(str, Enum):
    REGISTRATION = "registration"
    NIGHT = "night"
    DISCUSSION = "discussion"
    VOTE = "vote"
    ENDED = "ended"


@dataclass
class Player:
    user_id: int
    name: str
    role: Role = Role.CIVILIAN
    alive: bool = True


@dataclass
class MafiaGame:
    chat_id: int
    starter_id: int
    players: dict[int, Player] = field(default_factory=dict)
    phase: Phase = Phase.REGISTRATION
    phase_id: int = 0  # растёт при каждой смене фазы — «протухшие» таймеры видят это и молчат
    night_no: int = 0
    lobby_message_id: int | None = None
    vote_message_id: int | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    timer_task: asyncio.Task | None = None

    # ночные действия
    mafia_votes: dict[int, int] = field(default_factory=dict)  # кто из мафии -> в кого
    doctor_choice: int | None = None
    commissar_done: bool = False
    last_healed: int | None = None  # доктор не может лечить одного и того же две ночи подряд

    # дневное голосование: голосующий -> цель (None = воздержался)
    day_votes: dict[int, int | None] = field(default_factory=dict)

    def alive_players(self) -> list[Player]:
        return [p for p in self.players.values() if p.alive]

    def alive_with_role(self, role: Role) -> list[Player]:
        return [p for p in self.alive_players() if p.role == role]


def mafia_count_for(n_players: int) -> int:
    if n_players >= 11:
        return 3
    if n_players >= 6:
        return 2
    return 1


def assign_roles(game: MafiaGame) -> None:
    """Раздаёт роли: N мафии, доктор, комиссар (от 6 игроков), остальные мирные."""
    ids = list(game.players)
    n = len(ids)
    roles = [Role.MAFIA] * mafia_count_for(n) + [Role.DOCTOR]
    if n >= 6:
        roles.append(Role.COMMISSAR)
    roles += [Role.CIVILIAN] * (n - len(roles))
    random.shuffle(roles)
    for uid, role in zip(ids, roles):
        game.players[uid].role = role


def check_winner(game: MafiaGame) -> str | None:
    """'mafia' / 'city' / None (игра продолжается)."""
    mafia = len(game.alive_with_role(Role.MAFIA))
    others = len(game.alive_players()) - mafia
    if mafia == 0:
        return "city"
    if mafia >= others:
        return "mafia"
    return None


def night_kill_target(game: MafiaGame) -> int | None:
    """Жертва мафии: большинство голосов, при ничьей — случайно из лидеров."""
    if not game.mafia_votes:
        return None
    counts = Counter(game.mafia_votes.values())
    top = max(counts.values())
    candidates = [uid for uid, n in counts.items() if n == top]
    return random.choice(candidates)


def day_lynch_target(game: MafiaGame) -> int | None:
    """Кого казнит город: строгое большинство, при ничьей — никого."""
    votes = [t for t in game.day_votes.values() if t is not None]
    if not votes:
        return None
    counts = Counter(votes)
    top = max(counts.values())
    candidates = [uid for uid, n in counts.items() if n == top]
    return candidates[0] if len(candidates) == 1 else None


def night_actions_complete(game: MafiaGame) -> bool:
    """Все живые ночные роли сделали ход — фазу можно завершать досрочно."""
    for p in game.alive_with_role(Role.MAFIA):
        if p.user_id not in game.mafia_votes:
            return False
    if game.alive_with_role(Role.DOCTOR) and game.doctor_choice is None:
        return False
    if game.alive_with_role(Role.COMMISSAR) and not game.commissar_done:
        return False
    return True
