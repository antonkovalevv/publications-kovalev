"""Сверка премируемых публикаций со сведениями сервиса метаданных."""

import pandas as pd

from src.client import FOUND, NOT_FOUND, WorkResult
from src.criteria import Bonus
from src.fund import best_share, payments, person_totals
from src.loaders import CrossrefWork

CONFIRMED = "подтверждена"
NOT_IN_SERVICE = "не найдена в сервисе"
NO_ANSWER = "сервис недоступен"
YEAR_MISMATCH = "расхождение года"


def decide(result: WorkResult, year: int) -> tuple[str, str]:
    """Решение по публикации и его причина."""
    if result.status == NOT_FOUND:
        return NOT_IN_SERVICE, "сервис ответил 404"

    if result.status != FOUND or result.work is None:
        return NO_ANSWER, "нет ответа сервиса, проверить позже"

    work = CrossrefWork.model_validate(result.work)
    issued = work.issued

    if issued is None or not issued.date_parts or not issued.date_parts[0]:
        return YEAR_MISMATCH, "в ответе сервиса отсутствует год публикации"

    service_year = issued.date_parts[0][0]

    if service_year != year:
        return YEAR_MISMATCH, f"в сервисе {service_year}, в выгрузке {year}"

    return CONFIRMED, ""


def verify_rows(rows: pd.DataFrame, results: list[WorkResult]) -> pd.DataFrame:
    """Решения по публикациям: столбцы doi, decision, reason."""
    years = rows.drop_duplicates("doi").set_index("doi")["year"]
    records = [(r.doi, *decide(r, int(years[r.doi]))) for r in results]
    return pd.DataFrame(records, columns=["doi", "decision", "reason"])


def confirmed_rows(
    rows: pd.DataFrame, decisions: pd.DataFrame
) -> pd.DataFrame:
    """Строки «публикация — сотрудник» подтверждённых публикаций."""
    confirmed_dois = decisions.loc[decisions["decision"] == CONFIRMED, "doi"]
    return rows.loc[rows["doi"].isin(confirmed_dois)].reset_index(drop=True)


def review_rows(rows: pd.DataFrame, decisions: pd.DataFrame) -> pd.DataFrame:
    """Строки неподтверждённых публикаций — для ручной проверки."""
    review = decisions[decisions["decision"] != CONFIRMED]
    return review.merge(rows, on="doi", validate="one_to_many")


def distribute(rows: pd.DataFrame, bonus: Bonus) -> pd.DataFrame:
    """Распределение фонда и подсчёт публикаций по сотрудникам."""
    totals = person_totals(rows, bonus.person_cap)

    if totals.empty:
        totals["share"] = pd.Series(dtype=float)
        totals["paid"] = pd.Series(dtype="int64")
        totals["publications"] = pd.Series(dtype="int64")
        return totals

    share = best_share(totals["capped"].to_numpy(), bonus.fund)
    paid = payments(totals, share, bonus.fund)

    publications = (
        rows.groupby("staff_id")["doi"].nunique().rename("publications")
    )
    return paid.merge(
        publications,
        on="staff_id",
        how="left",
        validate="one_to_one",
    ).assign(publications=lambda frame: frame["publications"].astype("int64"))
