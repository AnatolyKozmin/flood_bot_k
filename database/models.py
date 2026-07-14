from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Activists(Base):
    """Участник актива (импортируется из Excel)."""

    __tablename__ = "activists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tg_username: Mapped[str] = mapped_column(String, default="")

    fio: Mapped[str] = mapped_column(String, default="")
    email: Mapped[str] = mapped_column(String, default="")
    studak: Mapped[int] = mapped_column(Integer, default=0)
    group: Mapped[str] = mapped_column(String, default="")
    phone: Mapped[str] = mapped_column(String, default="")  # храним строкой
    clothes_size: Mapped[int] = mapped_column(Integer, default=0)
    someone_div: Mapped[str] = mapped_column(String, default="")
    birthday: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    ik_div: Mapped[str] = mapped_column(String, default="")


class Quotes(Base):
    """Сохранённая цитата из чата."""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    tg_id: Mapped[str] = mapped_column(String)
    tg_username: Mapped[str] = mapped_column(String)
    text_of_quotes: Mapped[str] = mapped_column(String)


class MafiaStats(Base):
    """Статистика игр в мафию: по игроку на чат."""

    __tablename__ = "mafia_stats"
    __table_args__ = (UniqueConstraint("chat_id", "tg_id", name="uq_mafia_chat_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    chat_id: Mapped[int] = mapped_column(BigInteger)
    tg_id: Mapped[int] = mapped_column(BigInteger)
    display_name: Mapped[str] = mapped_column(String, default="")

    games: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    wins_mafia: Mapped[int] = mapped_column(Integer, default=0)
    wins_city: Mapped[int] = mapped_column(Integer, default=0)
