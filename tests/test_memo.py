"""Тесты формирования служебной записки."""

from datetime import date

import pandas as pd
import pytest
from docx import Document

from src.criteria import Bonus, Criteria, Memo
from src.memo import (
    EMPLOYEES,
    PUBLICATIONS,
    RUBLES,
    MemoInfo,
    amount_words,
    format_amount,
    memo_context,
    plural,
    render_memo,
)


@pytest.fixture
def info() -> MemoInfo:
    return MemoInfo(
        memo=Memo(
            recipient="Директору института ПИИТМ",
            sender="заведующего кафедрой АСУБП",
            signer="Заведующий кафедрой АСУБП",
        ),
        criteria=Criteria(
            basis="Положение о премировании",
            year_from=2025,
            year_to=2025,
            max_level=2,
            registry_version="ЕГПНИ, версия от 01.09.2026",
        ),
        bonus=Bonus(
            basis="Положение о премировании",
            department="АСУБП",
            level_1=60_000,
            level_2=30_000,
            person_cap=100_000,
            fund=60_000,
            min_payment=1,
        ),
        run_id=7,
        registry_sha256="123456789abc" + "0" * 52,
        review=1,
        today=date(2026, 11, 20),
    )


@pytest.fixture
def paid() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "staff_id": "S1",
                "full_name": "Алексей Иванов",
                "publications": 2,
                "accrued": 100_000,
                "share": 0.4615,
                "paid": 46_150,
            },
            {
                "staff_id": "S2",
                "full_name": "Борис Петров",
                "publications": 1,
                "accrued": 30_000,
                "share": 0.4615,
                "paid": 13_845,
            },
        ]
    )


@pytest.mark.parametrize(
    ("number", "forms", "expected"),
    [
        (1, PUBLICATIONS, "публикация"),
        (21, PUBLICATIONS, "публикация"),
        (101, PUBLICATIONS, "публикация"),
        (2, PUBLICATIONS, "публикации"),
        (4, PUBLICATIONS, "публикации"),
        (22, PUBLICATIONS, "публикации"),
        (5, PUBLICATIONS, "публикаций"),
        (11, PUBLICATIONS, "публикаций"),
        (12, PUBLICATIONS, "публикаций"),
        (14, PUBLICATIONS, "публикаций"),
        (25, PUBLICATIONS, "публикаций"),
        (111, PUBLICATIONS, "публикаций"),
        (0, PUBLICATIONS, "публикаций"),
        (1, EMPLOYEES, "сотрудник"),
        (2, EMPLOYEES, "сотрудника"),
        (5, EMPLOYEES, "сотрудников"),
        (1, RUBLES, "рубль"),
        (2, RUBLES, "рубля"),
        (5, RUBLES, "рублей"),
    ],
)
def test_plural(
    number: int,
    forms: tuple[str, str, str],
    expected: str,
) -> None:
    assert plural(number, forms) == expected


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (599_940, "599 940"),
        (600, "600"),
        (1_000_000, "1 000 000"),
    ],
)
def test_format_amount(amount: int, expected: str) -> None:
    assert format_amount(amount) == expected


def test_memo_context(paid: pd.DataFrame, info: MemoInfo) -> None:
    context = memo_context(paid, info)

    assert context["people"] == "2 сотрудника"
    assert context["publications"] == "3 публикации"
    assert context["total"] == "59 995 рублей"
    assert context["review"] == "1 публикация"
    assert context["date"] == "20.11.2026"
    assert context["period"] == "2025 год"
    assert context["sha"] == "123456789abc"
    assert context["total_words"].split() == [
        "Пятьдесят",
        "девять",
        "тысяч",
        "девятьсот",
        "девяносто",
        "пять",
        "рублей",
    ]
    assert len(context["rows"]) == 2
    assert context["rows"][0]["name"] == "Алексей Иванов"
    assert context["rows"][1]["name"] == "Борис Петров"


def test_render_memo(
    paid: pd.DataFrame,
    info: MemoInfo,
    tmp_path,
) -> None:
    context = memo_context(paid, info)
    output = tmp_path / "memo.docx"

    render_memo(
        template=__import__("pathlib").Path("templates/memo.docx"),
        context=context,
        path=output,
    )

    assert output.exists()

    document = Document(output)
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    text = "\n".join(paragraphs)

    assert "Директору института ПИИТМ" in text
    assert "Служебная записка" in text
    assert len(document.tables) >= 1

    table_text = [
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    ]
    joined_table = "\n".join(table_text)

    assert "Алексей Иванов" in joined_table
    assert "Борис Петров" in joined_table
    assert "59 995" in joined_table


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (600_000, "Шестьсот тысяч рублей"),
        (1, "Один рубль"),
        (2, "Два рубля"),
        (1_000, "Одна тысяча рублей"),
        (2_000, "Две тысячи рублей"),
        (11_000, "Одиннадцать тысяч рублей"),
        (21_321, "Двадцать одна тысяча триста двадцать один рубль"),
        (1_000_000, "Один миллион рублей"),
        (0, "Ноль рублей"),
        (
            599_940,
            "Пятьсот девяносто девять тысяч девятьсот сорок рублей",
        ),
    ],
)
def test_amount_words(amount: int, expected: str) -> None:
    assert amount_words(amount) == expected


def test_amount_words_rejects_invalid_values() -> None:
    with pytest.raises(TypeError):
        amount_words(1.5)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        amount_words(-1)

    with pytest.raises(ValueError):
        amount_words(1_000_000_000)


def test_memo_context_total_words_matches_amount_words(
    paid: pd.DataFrame,
    info: MemoInfo,
) -> None:
    context = memo_context(paid, info)

    assert context["total_words"] == amount_words(int(paid["paid"].sum()))
