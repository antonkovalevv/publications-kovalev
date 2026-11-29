import numpy as np
import pandas as pd
import pytest

from src.criteria import Matching
from src.matching import (
    AUTO,
    NOT_FOUND,
    REVIEW,
    assign,
    classify,
    match_publications,
    match_titles,
    normalize_title,
    numbers,
    quality,
)
from src.models import Journal, Publication

RULES = Matching(
    auto_accept=95,
    manual_review=85,
    author_accept=100,
    author_review=95,
    abbreviations={"j": "journal", "вестн": "вестник"},
)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("ВЕСТНИК Прикладной информатики.", "вестник прикладной информатики"),
        ("Учёные записки", "ученые записки"),
        ("Food & Nutrition", "food and nutrition"),
        ("Food Science: Theory, Practice", "food science theory practice"),
        ("J. of Food Science", "journal of food science"),
        ("Вестн. ун-та", "вестник ун та"),
        (None, ""),
    ],
)
def test_normalize_title(title: str | None, expected: str) -> None:
    assert normalize_title(title, RULES.abbreviations) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("вестник серия 2 экономика", ["2"]),
        ("proceedings of the 21st conference", ["21"]),
        ("journal of food science", []),
    ],
)
def test_numbers(title: str, expected: list[str]) -> None:
    assert numbers(title) == expected


@pytest.mark.parametrize(
    ("score", "same_numbers", "expected"),
    [
        (100, True, AUTO),
        (95, True, AUTO),
        (94, True, REVIEW),
        (85, True, REVIEW),
        (84, True, NOT_FOUND),
        (99, False, NOT_FOUND),
    ],
)
def test_classify(score: float, same_numbers: bool, expected: str) -> None:
    assert classify(score, same_numbers, RULES) == expected


def test_match_titles() -> None:
    journals = pd.DataFrame(
        {
            "journal_id": ["J1", "J2", "J3"],
            "title": [
                "Journal of Food Engineering",
                "Вестник Тихокамского центра. Серия 2. Экономика",
                "Труды Малозаводского аграрного университета",
            ],
        }
    )
    titles = [
        "J. of Food Engineering",
        "Вестник Тихокамского центра. Серия 3. Экономика",
        "Труды Малозаводского государственного университета",
        "Proceedings of the 5th Workshop on Robotics",
    ]

    result = match_titles(titles, journals, RULES)

    assert result["journal_id"].tolist() == ["J1", "J2", "J3", "J1"]
    assert result["status"].tolist() == [
        AUTO,
        NOT_FOUND,
        REVIEW,
        NOT_FOUND,
    ]
    assert result["same_numbers"].tolist() == [True, False, True, False]


def test_quality_precision_and_recall() -> None:
    found = pd.DataFrame(
        {
            "score": [100, 96, 90, 97],
            "same_numbers": [True, True, True, False],
            "journal_id": ["J1", "J2", "J3", "J4"],
        }
    )
    labels = pd.DataFrame(
        {
            "journal_id": ["J1", "J3", "J3", None],
        }
    )

    precision_95, recall_95 = quality(found, labels, threshold=95)
    precision_90, recall_90 = quality(found, labels, threshold=90)

    assert precision_95 == pytest.approx(0.5)
    assert recall_95 == pytest.approx(1 / 3)
    assert precision_90 == pytest.approx(2 / 3)
    assert recall_90 == pytest.approx(2 / 3)


def test_match_publications_uses_issn_then_title() -> None:
    journal = Journal(
        title="Вестник прикладной информатики",
        issn_print="20712456",
        issn_online=None,
        level=2,
    )
    registry = {"20712456": journal}

    publications = [
        Publication(
            title="Публикация 1",
            journal_title="Совершенно другое название",
            issns=["20712456"],
        ),
        Publication(
            title="Публикация 2",
            journal_title="Вестн. прикладной информатики",
        ),
        Publication(
            title="Публикация 3",
        ),
    ]

    result = match_publications(publications, registry, RULES)

    assert result[0][1] is journal
    assert result[0][2] == 1.0

    assert result[1][1] is journal
    assert result[1][2] == 1.0

    assert result[2][1] is None
    assert result[2][2] == 0.0


def test_match_publications_without_rules_uses_only_issn() -> None:
    journal = Journal(
        title="Вестник прикладной информатики",
        issn_print="20712456",
        issn_online=None,
        level=2,
    )
    registry = {"20712456": journal}

    publications = [
        Publication(
            title="Публикация 1",
            issns=["20712456"],
        ),
        Publication(
            title="Публикация 2",
            journal_title="Вестник прикладной информатики",
        ),
    ]

    result = match_publications(publications, registry)

    assert result[0][1] is journal
    assert result[1][1] is None


def test_assign_maximizes_total_similarity() -> None:
    scores = np.array(
        [
            [85.1, 90.0],
            [76.7, 88.6],
        ]
    )

    assert assign(scores) == [(0, 0), (1, 1)]
