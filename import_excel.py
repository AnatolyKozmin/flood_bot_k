"""Импорт активистов из Excel в БД.

Ожидаемые столбцы (по порядку, начиная с A, первая строка — заголовки):
    A Фио | B Почта | C Студенческий | D Группа | E Телефон | F Телеграм |
    G Размер | H Другие_подразделения | I День_рождения | J Ссылка_ВК |
    K В_активе | L Направление
"""
import asyncio
from datetime import datetime

import openpyxl

from database.dao import ActivistsDAO
from database.engine import async_session_maker, init_db

# Порядок столбцов Excel -> поля модели.
# J (ссылка ВК) в модели не хранится, поэтому ik_div указан дважды:
# значение из J перезапишется настоящим направлением из L.
COLUMNS = [
    "fio",           # A
    "email",         # B
    "studak",        # C
    "group",         # D
    "phone",         # E
    "tg_username",   # F
    "clothes_size",  # G
    "someone_div",   # H
    "birthday",      # I
    "ik_div",        # J (ссылка ВК — игнорируется)
    "is_active",     # K
    "ik_div",        # L (настоящее направление)
]


def _to_int(value) -> int:
    try:
        return int(value) if value not in (None, "") else 0
    except (ValueError, TypeError):
        return 0


def _to_date(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return datetime.strptime(value.strip(), "%d.%m.%Y")
        except ValueError:
            return None
    return None


def _convert(col_name: str, value):
    if col_name in ("studak", "clothes_size"):
        return _to_int(value)
    if col_name == "birthday":
        return _to_date(value)
    if col_name == "is_active":
        return bool(value)
    if col_name == "tg_username":
        return str(value or "").strip().lstrip("@")
    return str(value or "").strip()


async def import_from_excel(excel_path: str) -> None:
    await init_db()

    workbook = openpyxl.load_workbook(excel_path)
    sheet = workbook.active

    imported = 0
    async with async_session_maker() as session:
        dao = ActivistsDAO(session)
        for row_idx, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            if not any(row):
                continue
            try:
                data = {
                    col: _convert(col, row[i] if i < len(row) else None)
                    for i, col in enumerate(COLUMNS)
                }
                await dao.create(**data)
                imported += 1
                print(f"✅ Строка {row_idx}: {data.get('fio')}")
            except Exception as e:  # noqa: BLE001 — не роняем весь импорт из-за одной строки
                print(f"❌ Ошибка в строке {row_idx}: {e}")

    print(f"\n🎉 Импорт завершён. Добавлено записей: {imported}")


if __name__ == "__main__":
    excel_file = "activ.xlsx"  # положи файл рядом или укажи свой путь
    asyncio.run(import_from_excel(excel_file))
