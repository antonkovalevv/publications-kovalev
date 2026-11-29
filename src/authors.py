"""Сопоставление авторов без ORCID со справочником сотрудников."""

import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process

from src.criteria import Matching
from src.matching import AUTO, REVIEW, assign

# транслитерация, использованная в выгрузке публикаций
ONE_LETTER = dict(zip("абвгдезийклмнопрстуфыэ", "abvgdeziyklmnoprstufye"))
TRANSLIT = str.maketrans(
    ONE_LETTER
    | {"ё": "e", "ж": "zh", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh"}
    | {"щ": "shch", "ъ": "", "ь": "", "ю": "yu", "я": "ya"}
)


def translit(text: str) -> str:
    """Записывает русский текст латиницей."""
    return text.lower().translate(TRANSLIT)


def author_key(author: str) -> str:
    """Запись автора «Фамилия И. О.» -> «фамилия ио»."""
    text = author.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text)
    words = text.split()

    if not words:
        return ""

    return words[0] + " " + "".join(words[1:])


def staff_keys(full_name: str) -> tuple[str, str]:
    """ФИО сотрудника -> запись кириллицей и латиницей."""
    surname, name, patronymic = full_name.lower().replace("ё", "е").split()
    cyrillic = f"{surname} {name[0]}{patronymic[0]}"
    initials = translit(name)[0] + translit(patronymic)[0]
    return cyrillic, f"{translit(surname)} {initials}"


def name_scores(authors: list[str], staff: pd.DataFrame) -> np.ndarray:
    """Сходство каждого автора с каждым сотрудником, %."""
    keys = [staff_keys(name) for name in staff["full_name"]]
    query = [author_key(author) for author in authors]

    cyrillic = process.cdist(
        query, [key[0] for key in keys], scorer=fuzz.ratio
    )
    latin = process.cdist(query, [key[1] for key in keys], scorer=fuzz.ratio)

    return np.maximum(cyrillic, latin)


def match_authors(
    candidates: pd.DataFrame,
    found: pd.DataFrame,
    staff: pd.DataFrame,
    rules: Matching,
) -> pd.DataFrame:
    """Авторы без ORCID -> сотрудники кафедры внутри каждой публикации.

    candidates — авторы без ORCID (doi, author); found — сотрудники,
    уже найденные по ORCID (doi, staff_id): им пара не назначается.
    """
    found_by_doi = (
        found.groupby("doi")["staff_id"].agg(set).to_dict()
        if not found.empty
        else {}
    )

    rows = []

    for doi, group in candidates.groupby("doi"):
        excluded = found_by_doi.get(doi, set())
        available = staff.loc[~staff["staff_id"].isin(excluded)]

        if available.empty:
            continue

        authors = group["author"].tolist()
        scores = name_scores(authors, available)
        pairs = assign(scores)

        for author_idx, staff_idx in pairs:
            score = float(scores[author_idx, staff_idx])

            if score < rules.author_review:
                continue

            employee = available.iloc[staff_idx]

            rows.append(
                {
                    "doi": doi,
                    "author": authors[author_idx],
                    "staff_id": employee["staff_id"],
                    "full_name": employee["full_name"],
                    "score": score,
                    "status": (
                        AUTO if score >= rules.author_accept else REVIEW
                    ),
                }
            )

    return pd.DataFrame(
        rows,
        columns=[
            "doi",
            "author",
            "staff_id",
            "full_name",
            "score",
            "status",
        ],
    )


def name_rows(
    accepted: pd.DataFrame,
    authorships: pd.DataFrame,
    names: pd.DataFrame,
) -> pd.DataFrame:
    """Строки «публикация — сотрудник — сумма» для найденных по ФИО."""
    author_counts = (
        authorships.groupby("doi").size().rename("n_authors").reset_index()
    )

    result = accepted.merge(
        author_counts,
        on="doi",
        how="inner",
        validate="one_to_one",
    )

    result = result.merge(
        names[["doi", "staff_id", "full_name"]],
        on="doi",
        how="inner",
        validate="one_to_many",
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
