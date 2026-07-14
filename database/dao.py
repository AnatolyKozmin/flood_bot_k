from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Activists, MafiaStats, Quotes


class BaseDAO:
    """Базовый CRUD для всех DAO."""

    model = None

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, **kwargs):
        obj = self.model(**kwargs)
        self.session.add(obj)
        await self.session.commit()
        return obj

    async def get_by_id(self, obj_id: int):
        result = await self.session.execute(
            select(self.model).where(self.model.id == obj_id)
        )
        return result.scalar_one_or_none()

    async def update(self, obj_id: int, **kwargs):
        obj = await self.get_by_id(obj_id)
        if obj:
            for key, value in kwargs.items():
                setattr(obj, key, value)
            await self.session.commit()
        return obj

    async def delete(self, obj_id: int) -> bool:
        obj = await self.get_by_id(obj_id)
        if obj:
            await self.session.delete(obj)
            await self.session.commit()
            return True
        return False

    async def get_all(self) -> list:
        result = await self.session.execute(select(self.model))
        return list(result.scalars().all())


class ActivistsDAO(BaseDAO):
    model = Activists

    async def get_random_activist(self):
        """Случайный активист."""
        result = await self.session.execute(
            select(self.model).order_by(func.random()).limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_username(self, tg_username: str):
        """Поиск по tg-нику (без @)."""
        clean = (tg_username or "").strip().lstrip("@")
        result = await self.session.execute(
            select(self.model).where(self.model.tg_username == clean)
        )
        return result.scalar_one_or_none()


class QuotesDAO(BaseDAO):
    model = Quotes

    async def get_random_quote(self):
        """Случайная сохранённая цитата."""
        result = await self.session.execute(
            select(self.model).order_by(func.random()).limit(1)
        )
        return result.scalar_one_or_none()


class MafiaStatsDAO(BaseDAO):
    model = MafiaStats

    async def record_game(
        self, chat_id: int, results: list[tuple[int, str, bool, bool]]
    ) -> None:
        """Записывает результат партии одним коммитом.

        results: список кортежей (tg_id, display_name, won, was_mafia).
        """
        for tg_id, name, won, was_mafia in results:
            res = await self.session.execute(
                select(self.model).where(
                    self.model.chat_id == chat_id, self.model.tg_id == tg_id
                )
            )
            row = res.scalar_one_or_none()
            if row is None:
                row = self.model(
                    chat_id=chat_id, tg_id=tg_id,
                    games=0, wins=0, wins_mafia=0, wins_city=0,
                )
                self.session.add(row)
            row.display_name = name
            row.games += 1
            if won:
                row.wins += 1
                if was_mafia:
                    row.wins_mafia += 1
                else:
                    row.wins_city += 1
        await self.session.commit()

    async def top_for_chat(self, chat_id: int, limit: int = 10) -> list:
        """Топ игроков чата по числу побед."""
        result = await self.session.execute(
            select(self.model)
            .where(self.model.chat_id == chat_id)
            .order_by(self.model.wins.desc(), self.model.games.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
