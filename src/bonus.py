"""Предварительный расчёт премирования авторов-сотрудников кафедры."""

from typing import ClassVar

import duckdb
import pandas as pd
import pandera.pandas as pa
from pandera.typing import Series

from src.criteria import Bonus, Criteria
from src.models import Decision
from src.rules import decide

ORCID = r"[0-9]{15}[0-9X]"


class BonusRows(pa.DataFrameModel):
    """Проверка строк предварительного премирования."""

    doi: Series[str]
    staff_id: Series[str]
    level: Series[int] = pa.Field(isin=[1, 2])
    n_authors: Series[int] = pa.Field(ge=1)
    amount: Series[int] = pa.Field(gt=0)

    class Config:
        unique: ClassVar[list[str]] = ["doi", "staff_id"]


def orcid_check_ok(value: str) -> bool:
    """Проверяет контрольный символ ORCID по ISO 7064 MOD 11-2."""
    if len(value) != 16 or not value[:15].isdigit():
        return False

    if value[-1] not in "0123456789X":
        return False

    total = 0
    for digit in value[:15]:
        total = (total + int(digit)) * 2

    remainder = (12 - total % 11) % 11
    check_digit = "X" if remainder == 10 else str(remainder)

    return value[-1] == check_digit


def normalize_orcid_column(orcid: pd.Series) -> pd.Series:
    """Нормализует ORCID и проверяет контрольный символ."""
    chars = orcid.str.upper().str.replace(r"[^0-9X]", "", regex=True)
    valid_format = chars.str.fullmatch(ORCID)
    checksum_ok = chars.where(valid_format).apply(
        lambda value: orcid_check_ok(value) if pd.notna(value) else False
    )
    return chars.where(valid_format & checksum_ok)


def department_staff(staff: pd.DataFrame, department: str) -> pd.DataFrame:
    """Сотрудники кафедры с ORCID: по одной строке на ORCID.

    Столбцы результата: orcid (нормализованный), staff_id, full_name.
    Повтор ORCID среди сотрудников кафедры — ошибка (ValueError).
    """
    result = staff.loc[staff["department"] == department].copy()
    result["orcid"] = normalize_orcid_column(result["orcid"])
    result = result.dropna(subset=["orcid"])

    if result["orcid"].duplicated().any():
        raise ValueError("ORCID указан у нескольких сотрудников кафедры")

    return result[["orcid", "staff_id", "full_name"]].reset_index(drop=True)


def accepted_publications(
    matched: pd.DataFrame, criteria: Criteria, bonus: Bonus
) -> pd.DataFrame:
    """Засчитанные публикации с суммой премирования за публикацию.

    Публикация засчитывается, если год входит в отчётный период, а уровень
    издания не ниже порогового (правило функции decide из работы 3).
    Добавляется столбец pub_amount: сумма за публикацию по её уровню.
    """
    accepted = matched.loc[
        matched.apply(
            lambda row: (
                pd.notna(row["year"])
                and pd.notna(row["level"])
                and decide(int(row["year"]), int(row["level"]), criteria)
                == Decision.ACCEPTED
            ),
            axis=1,
        )
    ].copy()

    amounts = {1: bonus.level_1, 2: bonus.level_2}
    accepted["pub_amount"] = accepted["level"].map(amounts)

    if accepted["pub_amount"].isna().any():
        raise ValueError("Для уровня публикации не задана сумма премирования")

    return accepted


def bonus_table(
    matched: pd.DataFrame,
    authorships: pd.DataFrame,
    staff: pd.DataFrame,
    criteria: Criteria,
    bonus: Bonus,
) -> pd.DataFrame:
    """Строки «публикация — сотрудник кафедры — сумма».

    Столбцы результата: doi, year, level, n_authors, staff_id, full_name,
    amount. Строки упорядочены по full_name, затем по doi.
    """
    accepted = accepted_publications(matched, criteria, bonus)

    author_counts = (
        authorships.groupby("doi").size().rename("n_authors").reset_index()
    )

    authors = authorships.copy()
    authors["orcid"] = normalize_orcid_column(authors["orcid"])
    authors = authors.dropna(subset=["orcid"])

    department = department_staff(staff, bonus.department)

    result = accepted.merge(
        author_counts,
        on="doi",
        how="inner",
        validate="one_to_one",
    )
    result = result.merge(
        authors[["doi", "orcid"]],
        on="doi",
        how="inner",
        validate="one_to_many",
    )
    result = result.merge(
        department,
        on="orcid",
        how="inner",
        validate="many_to_one",
    )

    result["amount"] = result["pub_amount"] // result["n_authors"]

    return (
        result[
            [
                "doi",
                "year",
                "level",
                "n_authors",
                "staff_id",
                "full_name",
                "amount",
            ]
        ]
        .sort_values(["full_name", "doi"])
        .reset_index(drop=True)
    )


def summary_by_person(bonus_rows: pd.DataFrame) -> pd.DataFrame:
    """Итоги по сотрудникам: число публикаций и сумма."""
    relation = duckdb.sql("""
        SELECT full_name,
               count(*) AS publications,
               CAST(sum(amount) AS BIGINT) AS amount
        FROM bonus_rows
        GROUP BY full_name
        ORDER BY amount DESC, full_name
    """)
    if relation is None:  # запрос не вернул таблицу
        raise ValueError("пустой результат запроса")
    return relation.df()
