"""Служебная записка на премирование по шаблону DOCX."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from docxtpl import DocxTemplate

from src.criteria import Bonus, Criteria, Memo

PUBLICATIONS = ("публикация", "публикации", "публикаций")
EMPLOYEES = ("сотрудник", "сотрудника", "сотрудников")
RUBLES = ("рубль", "рубля", "рублей")

ONES_MALE = (
    "ноль",
    "один",
    "два",
    "три",
    "четыре",
    "пять",
    "шесть",
    "семь",
    "восемь",
    "девять",
    "десять",
    "одиннадцать",
    "двенадцать",
    "тринадцать",
    "четырнадцать",
    "пятнадцать",
    "шестнадцать",
    "семнадцать",
    "восемнадцать",
    "девятнадцать",
)
ONES_FEMALE = (
    "ноль",
    "одна",
    "две",
    "три",
    "четыре",
    "пять",
    "шесть",
    "семь",
    "восемь",
    "девять",
    "десять",
    "одиннадцать",
    "двенадцать",
    "тринадцать",
    "четырнадцать",
    "пятнадцать",
    "шестнадцать",
    "семнадцать",
    "восемнадцать",
    "девятнадцать",
)
TENS = (
    "",
    "",
    "двадцать",
    "тридцать",
    "сорок",
    "пятьдесят",
    "шестьдесят",
    "семьдесят",
    "восемьдесят",
    "девяносто",
)
HUNDREDS = (
    "",
    "сто",
    "двести",
    "триста",
    "четыреста",
    "пятьсот",
    "шестьсот",
    "семьсот",
    "восемьсот",
    "девятьсот",
)


@dataclass
class MemoInfo:
    """Сведения для записки, кроме таблицы выплат."""

    memo: Memo
    criteria: Criteria
    bonus: Bonus
    run_id: int
    registry_sha256: str
    review: int
    today: date


def plural(number: int, forms: tuple[str, str, str]) -> str:
    """Форма слова для числа: 1 публикация, 2 публикации, 5 публикаций."""
    last_two = abs(number) % 100
    last = abs(number) % 10

    if 11 <= last_two <= 14:
        return forms[2]
    if last == 1:
        return forms[0]
    if 2 <= last <= 4:
        return forms[1]
    return forms[2]


def format_amount(amount: int) -> str:
    """Сумма с разделением разрядов: 599940 -> «599 940»."""
    return f"{amount:,}".replace(",", " ")


def rubles(amount: int) -> str:
    """Сумма в рублях: «599 940 рублей», «1 рубль»."""
    return f"{format_amount(amount)} {plural(amount, RUBLES)}"


def period_text(criteria: Criteria) -> str:
    """Отчётный период: «2025 год» или «2024–2025 годы»."""
    if criteria.year_from == criteria.year_to:
        return f"{criteria.year_from} год"
    return f"{criteria.year_from}–{criteria.year_to} годы"


def _under_thousand(number: int, female: bool = False) -> str:
    """Число от 0 до 999 словами."""
    if number == 0:
        return ""

    parts: list[str] = []
    hundreds = number // 100
    remainder = number % 100

    if hundreds:
        parts.append(HUNDREDS[hundreds])

    if remainder < 20:
        if remainder:
            ones = ONES_FEMALE if female else ONES_MALE
            parts.append(ones[remainder])
    else:
        parts.append(TENS[remainder // 10])
        units = remainder % 10
        if units:
            ones = ONES_FEMALE if female else ONES_MALE
            parts.append(ones[units])

    return " ".join(parts)


def table_rows(paid: pd.DataFrame) -> list[dict[str, Any]]:
    """Строки таблицы записки: №, ФИО, публикации, начислено, к выплате."""
    result: list[dict[str, Any]] = []

    for number, (_, employee) in enumerate(
        paid.sort_values("full_name").iterrows(), start=1
    ):
        result.append(
            {
                "number": number,
                "name": str(employee["full_name"]),
                "publications": int(employee["publications"]),
                "accrued": format_amount(int(employee["accrued"])),
                "paid": format_amount(int(employee["paid"])),
            }
        )

    return result


def memo_context(paid: pd.DataFrame, info: MemoInfo) -> dict[str, Any]:
    """Значения полей шаблона записки."""
    people_count = len(paid)
    publication_count = int(paid["publications"].sum())
    total_paid = int(paid["paid"].sum())
    total_accrued = int(paid["accrued"].sum())
    share = float(paid["share"].iloc[0]) if not paid.empty else 0.0

    return {
        "recipient": info.memo.recipient,
        "sender": info.memo.sender,
        "signer": info.memo.signer,
        "date": info.today.strftime("%d.%m.%Y"),
        "basis": info.bonus.basis,
        "period": period_text(info.criteria),
        "people": f"{people_count} {plural(people_count, EMPLOYEES)}",
        "publications": (
            f"{publication_count} {plural(publication_count, PUBLICATIONS)}"
        ),
        "total": rubles(total_paid),
        "total_words": amount_words(total_paid),
        "fund": rubles(info.bonus.fund),
        "cap": rubles(info.bonus.person_cap),
        "share": f"{share:.2%}".replace(".", ","),
        "review": f"{info.review} {plural(info.review, PUBLICATIONS)}",
        "registry": info.criteria.registry_version,
        "sha": info.registry_sha256[:12],
        "run_id": info.run_id,
        "rows": table_rows(paid),
        "count": people_count,
        "accrued": format_amount(total_accrued),
        "paid": format_amount(total_paid),
    }


def render_memo(template: Path, context: dict[str, Any], path: Path) -> None:
    """Заполняет шаблон и сохраняет записку."""
    document = DocxTemplate(str(template))
    document.render(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def amount_words(amount: int) -> str:
    """Сумма прописью: 600000 -> «Шестьсот тысяч рублей»."""
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise TypeError("Сумма должна быть целым числом")
    if not 0 <= amount <= 999_999_999:
        raise ValueError("Сумма должна быть от 0 до 999 999 999")

    if amount == 0:
        return "Ноль рублей"

    parts: list[str] = []

    millions = amount // 1_000_000
    thousands = (amount // 1_000) % 1_000
    remainder = amount % 1_000

    if millions:
        parts.append(_under_thousand(millions))
        parts.append(plural(millions, ("миллион", "миллиона", "миллионов")))

    if thousands:
        parts.append(_under_thousand(thousands, female=True))
        parts.append(plural(thousands, ("тысяча", "тысячи", "тысяч")))

    if remainder:
        parts.append(_under_thousand(remainder))

    parts.append(plural(remainder, RUBLES))

    result = " ".join(parts)
    return result[0].upper() + result[1:]
