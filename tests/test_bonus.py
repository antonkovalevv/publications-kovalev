import pandas as pd
import pandera.pandas as pa
import pytest

from src.bonus import (
    BonusRows,
    accepted_publications,
    bonus_table,
    department_staff,
    normalize_orcid_column,
)
from src.criteria import Bonus, Criteria

CRITERIA = Criteria(
    basis="тестовый пример",
    year_from=2025,
    year_to=2026,
    max_level=2,
    registry_version="тестовая версия",
)

BONUS = Bonus(
    basis="тестовое положение",
    department="АСУБП",
    level_1=60000,
    level_2=30000,
    person_cap=100000,
    fund=600000,
    min_payment=20000,
)

VALID_ORCID = "0000000218250097"


def test_normalize_orcid_column_checks_checksum() -> None:
    values = pd.Series(
        [
            "0000-0002-1825-0097",
            "0000-0002-1825-0098",
            None,
            "https://orcid.org/0000-0002-1825-0097",
            "0000000218250097",
            " 0000-0002-1694-233x ",
            "0000-0002-1825-009",
        ]
    )

    result = normalize_orcid_column(values)

    assert result.iloc[0] == VALID_ORCID
    assert pd.isna(result.iloc[1])
    assert pd.isna(result.iloc[2])
    assert result.iloc[3] == VALID_ORCID
    assert result.iloc[4] == VALID_ORCID
    assert result.iloc[5] == "000000021694233X"
    assert pd.isna(result.iloc[6])


def test_department_staff_selects_department_and_normalizes_orcid() -> None:
    staff = pd.DataFrame(
        {
            "orcid": [VALID_ORCID, VALID_ORCID],
            "staff_id": ["1", "2"],
            "full_name": ["Иванов Иван", "Петров Пётр"],
            "department": ["АСУБП", "Другая кафедра"],
        }
    )

    result = department_staff(staff, "АСУБП")

    assert len(result) == 1
    assert result.iloc[0]["orcid"] == VALID_ORCID
    assert result.iloc[0]["staff_id"] == "1"


def test_department_staff_rejects_duplicate_orcid() -> None:
    staff = pd.DataFrame(
        {
            "orcid": [VALID_ORCID, VALID_ORCID],
            "staff_id": ["1", "2"],
            "full_name": ["Иванов Иван", "Петров Пётр"],
            "department": ["АСУБП", "АСУБП"],
        }
    )

    with pytest.raises(ValueError):
        department_staff(staff, "АСУБП")


def test_accepted_publications_filters_period_and_level() -> None:
    matched = pd.DataFrame(
        {
            "doi": ["one", "two", "three", "four"],
            "year": [2024, 2025, 2026, 2027],
            "level": [1, 1, 3, 1],
        }
    )

    result = accepted_publications(matched, CRITERIA, BONUS)

    assert result["doi"].tolist() == ["two"]
    assert result.iloc[0]["pub_amount"] == BONUS.level_1


def test_bonus_table_divides_amount_by_all_authors_and_truncates() -> None:
    matched = pd.DataFrame(
        {
            "doi": ["publication"],
            "year": [2025],
            "level": [1],
        }
    )
    authorships = pd.DataFrame(
        {
            "doi": ["publication", "publication", "publication"],
            "orcid": [VALID_ORCID, None, "0000-0001-5109-3700"],
        }
    )
    staff = pd.DataFrame(
        {
            "orcid": [VALID_ORCID],
            "staff_id": ["1"],
            "full_name": ["Иванов Иван"],
            "department": ["АСУБП"],
        }
    )

    result = bonus_table(matched, authorships, staff, CRITERIA, BONUS)

    assert len(result) == 1
    assert result.iloc[0]["n_authors"] == 3
    assert result.iloc[0]["amount"] == 20000


def test_bonus_table_truncates_fraction_for_seven_authors() -> None:
    matched = pd.DataFrame(
        {
            "doi": ["publication"],
            "year": [2026],
            "level": [2],
        }
    )
    authorships = pd.DataFrame(
        {
            "doi": ["publication"] * 7,
            "orcid": [VALID_ORCID] + [None] * 6,
        }
    )
    staff = pd.DataFrame(
        {
            "orcid": [VALID_ORCID],
            "staff_id": ["1"],
            "full_name": ["Иванов Иван"],
            "department": ["АСУБП"],
        }
    )

    result = bonus_table(matched, authorships, staff, CRITERIA, BONUS)

    assert len(result) == 1
    assert result.iloc[0]["n_authors"] == 7
    assert result.iloc[0]["amount"] == 4285


def test_bonus_rows_rejects_duplicate_publication_employee() -> None:
    rows = pd.DataFrame(
        {
            "doi": ["publication", "publication"],
            "staff_id": ["1", "1"],
            "level": [1, 1],
            "n_authors": [3, 3],
            "amount": [20000, 20000],
        }
    )

    with pytest.raises(pa.errors.SchemaErrors):
        BonusRows.validate(rows, lazy=True)
