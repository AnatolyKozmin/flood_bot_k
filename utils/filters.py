from aiogram.filters import BaseFilter
from aiogram.types import Message


class FirstWord(BaseFilter):
    """Срабатывает, если первое слово сообщения равно cmd (без учёта регистра)."""

    def __init__(self, cmd: str) -> None:
        self.cmd = cmd.strip().casefold()

    async def __call__(self, message: Message) -> bool:
        if not message.text:
            return False
        parts = message.text.strip().split(maxsplit=1)
        return bool(parts) and parts[0].casefold() == self.cmd
