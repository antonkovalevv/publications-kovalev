"""Тесты проверки публикаций и распределения фонда."""

import pandas as pd
import pytest

from src.client import FOUND, NOT_FOUND, UNAVAILABLE, WorkResult
from src.criteria import Bonus
from src.verify import (
    CONFIRMED,
    NO_ANSWER,
    NOT_IN_SERVICE,
    YEAR_MISMATCH,
    confirmed_rows,
    decide,
    distribute,
    verify_rows,
)


@pytest.fixture
def bonus() -> Bonus:
    """Условия распределения фонда из методички."""
    return Bonus(
        basis="Положение о премировании",
        department="АСУБП",
        level_1=60_000,
        level_2=30_000,
        person_cap=100_000,
        fund=60_000,
        min_payment=1,
    )


def found_result(doi: str, year: int) -> WorkResult:
    """Создаёт успешный ответ Crossref."""
    return WorkResult(
        doi=doi,
        status=FOUND,
        work={
            "DOI": doi,
            "title": ["Test publication"],
            "issued": {"date-parts": [[year]]},
        },
        attempts=1,
    )


def test_decide_confirmed() -> None:
    result = found_result("d1", 2025)

    decision, reason = decide(result, 2025)

    assert decision == CONFIRMED
    assert reason == ""


def test_decide_year_mismatch() -> None:
    result = found_result("d1", 2024)

    decision, reason = decide(result, 2025)

    assert decision == YEAR_MISMATCH
    assert "2024" in reason


def test_decide_not_found() -> None:
    result = WorkResult("d1", NOT_FOUND, attempts=1)

    decision, reason = decide(result, 2025)

    assert decision == NOT_IN_SERVICE
    assert reason == "сервис ответил 404"


def test_decide_unavailable() -> None:
    result = WorkResult("d1", UNAVAILABLE, attempts=3)

    decision, reason = decide(result, 2025)

    assert decision == NO_ANSWER
    assert reason == "нет ответа сервиса, проверить позже"


def test_verify_rows_and_confirmed_rows() -> None:
    rows = pd.DataFrame(
        [
            {"doi": "d1", "year": 2025, "staff_id": "S1"},
            {"doi": "d2", "year": 2025, "staff_id": "S2"},
            {"doi": "d3", "year": 2025, "staff_id": "S1"},
        ]
    )

    results = [
        WorkResult("d1", NOT_FOUND, attempts=1),
        WorkResult("d2", UNAVAILABLE, attempts=3),
        found_result("d3", 2025),
    ]

    decisions = verify_rows(rows, results)
    confirmed = confirmed_rows(rows, decisions)

    assert decisions["doi"].tolist() == ["d1", "d2", "d3"]
    assert decisions["decision"].tolist() == [
        NOT_IN_SERVICE,
        NO_ANSWER,
        CONFIRMED,
    ]
    assert confirmed["doi"].tolist() == ["d3"]


def test_distribute(bonus: Bonus) -> None:
    rows = pd.DataFrame(
        [
            {
                "staff_id": "S1",
                "full_name": "Алексей Иванов",
                "amount": 60_000,
                "doi": "d1",
            },
            {
                "staff_id": "S1",
                "full_name": "Алексей Иванов",
                "amount": 52_500,
                "doi": "d2",
            },
            {
                "staff_id": "S2",
                "full_name": "Борис Петров",
                "amount": 30_000,
                "doi": "d3",
            },
        ]
    )

    result = distribute(rows, bonus)
    by_staff = result.set_index("staff_id")

    assert by_staff.loc["S1", "accrued"] == 112_500
    assert by_staff.loc["S1", "capped"] == 100_000
    assert by_staff.loc["S2", "capped"] == 30_000

    assert by_staff.loc["S1", "share"] == pytest.approx(0.4615)
    assert by_staff.loc["S2", "share"] == pytest.approx(0.4615)

    assert by_staff.loc["S1", "paid"] == 46_150
    assert by_staff.loc["S2", "paid"] == 13_845

    assert by_staff.loc["S1", "publications"] == 2
    assert by_staff.loc["S2", "publications"] == 1

    assert result["paid"].sum() <= bonus.fund
