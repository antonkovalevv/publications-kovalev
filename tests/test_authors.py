import pandas as pd

from src.authors import (
    author_key,
    match_authors,
    name_rows,
    name_scores,
    staff_keys,
)
from src.criteria import Matching
from src.matching import AUTO, REVIEW

RULES = Matching(
    auto_accept=95,
    manual_review=85,
    author_accept=100,
    author_review=95,
)

STAFF = pd.DataFrame(
    {
        "staff_id": ["S1", "S2", "S3"],
        "full_name": [
            "Веселов Виктор Андреевич",
            "Веселова Вера Александровна",
            "Воробьёв Юрий Петрович",
        ],
    }
)


def candidates(*rows: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["doi", "author"])


def test_author_key() -> None:
    assert author_key("Веселов В. А.") == "веселов ва"
    assert author_key("Veselov V.A.") == "veselov va"
    assert author_key("Воробьёв Ю.П.") == "воробьев юп"


def test_staff_keys() -> None:
    assert staff_keys("Воробьёв Юрий Петрович") == (
        "воробьев юп",
        "vorobev yp",
    )


def test_name_scores() -> None:
    authors = ["Vorobev Y.P.", "Веселова В. А."]
    scores = name_scores(authors, STAFF)

    assert scores.shape == (2, 3)
    assert scores[0, 2] == 100
    assert scores[1, 1] == 100
    assert scores[1, 0] < 100


def test_match_authors_assigns_distinct_employees() -> None:
    authors = candidates(
        ("d1", "Veselov V.A."),
        ("d1", "Veselova V.A."),
    )
    found = pd.DataFrame(columns=["doi", "staff_id"])

    result = match_authors(authors, found, STAFF, RULES)

    pairs = set(zip(result["author"], result["staff_id"]))
    assert pairs == {
        ("Veselov V.A.", "S1"),
        ("Veselova V.A.", "S2"),
    }
    assert result["status"].tolist() == [AUTO, AUTO]


def test_match_authors_excludes_orcid_matches() -> None:
    authors = candidates(
        ("d1", "Веселов В. А."),
        ("d1", "Петров П. П."),
    )
    found = pd.DataFrame(
        {
            "doi": ["d1"],
            "staff_id": ["S1"],
        }
    )

    result = match_authors(authors, found, STAFF, RULES)

    assert len(result) == 1
    assert result.iloc[0]["staff_id"] == "S2"
    assert result.iloc[0]["author"] == "Веселов В. А."
    assert result.iloc[0]["status"] == REVIEW


def test_name_rows_divides_by_all_publication_authors() -> None:
    accepted = pd.DataFrame(
        {
            "doi": ["d1"],
            "year": [2025],
            "level": [2],
            "pub_amount": [30000],
        }
    )
    authorships = pd.DataFrame({"doi": ["d1"] * 7})
    names = pd.DataFrame(
        {
            "doi": ["d1"],
            "staff_id": ["S1"],
            "full_name": ["Веселов Виктор Андреевич"],
        }
    )

    result = name_rows(accepted, authorships, names)

    assert len(result) == 1
    assert result.iloc[0]["n_authors"] == 7
    assert result.iloc[0]["amount"] == 4285
