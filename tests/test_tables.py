import pandas as pd
import pandera.pandas as pa
import pytest

from src.tables import (
    MatchedPublications,
    check_share,
    issn_keys,
    merge_registry,
    normalize_issn_column,
)


def test_normalize_issn_column() -> None:
    values = pd.Series(
        [
            " 1234-567x ",
            "1234567",
            "1234567X",
            None,
            "123-ABC",
            "0040\u20116090",
        ]
    )

    result = normalize_issn_column(values)

    assert result.iloc[0] == "1234567X"
    assert pd.isna(result.iloc[1])
    assert result.iloc[2] == "1234567X"
    assert pd.isna(result.iloc[3])
    assert pd.isna(result.iloc[4])
    assert result.iloc[5] == "00406090"


def test_issn_keys_combines_print_and_online_and_removes_repeated_rows() -> (
    None
):
    registry = pd.DataFrame(
        {
            "journal_id": [1, 1, 1],
            "issn_print": ["1111111X", "1111111X", "1111111X"],
            "issn_online": ["2222222X", "2222222X", "2222222X"],
            "level": [2, 2, 2],
            "area": ["A", "B", "C"],
        }
    )

    result = issn_keys(registry)

    assert len(result) == 2
    assert set(result["issn"]) == {"1111111X", "2222222X"}
    assert set(result["journal_id"]) == {1}
    assert not result["issn"].duplicated().any()


def test_issn_keys_rejects_issn_linked_to_different_journals() -> None:
    registry = pd.DataFrame(
        {
            "journal_id": [1, 2],
            "issn_print": ["1234567X", "1234567X"],
            "issn_online": [None, None],
            "level": [1, 2],
        }
    )

    with pytest.raises(ValueError):
        issn_keys(registry)


def test_merge_registry_matches_online_issn_and_keeps_unmatched() -> None:
    registry = pd.DataFrame(
        {
            "journal_id": [1, 1, 1],
            "issn_print": ["1111111X", "1111111X", "1111111X"],
            "issn_online": ["2222222X", "2222222X", "2222222X"],
            "level": [2, 2, 2],
            "area": ["A", "B", "C"],
        }
    )
    publications = pd.DataFrame(
        {
            "doi": ["10.1000/one", "10.1000/two"],
            "issn": ["2222222X", "9999999X"],
        }
    )

    matched, unmatched = merge_registry(publications, registry)

    assert len(matched) == 1
    assert matched.iloc[0]["doi"] == "10.1000/one"
    assert matched.iloc[0]["journal_id"] == 1
    assert matched.iloc[0]["level"] == 2

    assert len(unmatched) == 1
    assert unmatched.iloc[0]["doi"] == "10.1000/two"
    assert "journal_id" not in unmatched.columns


def test_check_share_returns_share_when_threshold_is_met() -> None:
    result = check_share(90, 100, 0.9)

    assert result == pytest.approx(0.9)


def test_check_share_raises_when_share_is_below_threshold() -> None:
    with pytest.raises(ValueError):
        check_share(85, 100, 0.9)


def test_matched_publications_accepts_valid_table() -> None:
    matched = pd.DataFrame(
        {
            "doi": ["10.1000/one", "10.1000/two"],
            "issn": ["1234567X", "7654321X"],
            "level": [1, 2],
        }
    )

    result = MatchedPublications.validate(matched, lazy=True)

    assert len(result) == 2


def test_matched_publications_rejects_duplicate_doi_and_invalid_level() -> (
    None
):
    matched = pd.DataFrame(
        {
            "doi": ["10.1000/one", "10.1000/one"],
            "issn": ["1234567X", "7654321X"],
            "level": [1, 5],
        }
    )

    with pytest.raises(pa.errors.SchemaErrors):
        MatchedPublications.validate(matched, lazy=True)
