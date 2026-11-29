import numpy as np
import pandas as pd
import pytest

from src.fund import best_share, payments, person_totals


def test_person_totals_applies_cap_per_employee() -> None:
    rows = pd.DataFrame(
        {
            "staff_id": ["S1", "S1", "S2"],
            "full_name": ["Иванов", "Иванов", "Петров"],
            "amount": [60000, 52500, 30000],
        }
    )

    result = person_totals(rows, cap=100000)
    totals = result.set_index("staff_id")

    assert totals.loc["S1", "accrued"] == 112500
    assert totals.loc["S1", "capped"] == 100000
    assert totals.loc["S2", "accrued"] == 30000
    assert totals.loc["S2", "capped"] == 30000


@pytest.mark.parametrize(
    ("capped", "fund", "expected"),
    [
        ([50000, 50000], 60000, 0.6),
        ([20000, 30000], 60000, 1.0),
    ],
)
def test_best_share(capped: list[int], fund: int, expected: float) -> None:
    result = best_share(np.array(capped), fund)
    assert result == pytest.approx(expected)


def test_payments_truncates_fractional_rubles() -> None:
    totals = pd.DataFrame(
        {
            "staff_id": ["S1", "S2"],
            "full_name": ["Иванов", "Петров"],
            "accrued": [33333, 50000],
            "capped": [33333, 50000],
        }
    )

    result = payments(totals, share=0.33333, fund=60000)

    assert result["share"].tolist() == [0.33333, 0.33333]
    assert result["paid"].tolist() == [11109, 16665]
    assert result["paid"].sum() <= 60000
