"""Тесты SQLite-кэша и истории запусков."""

import asyncio

import httpx
import pandas as pd
import respx

from src.client import FOUND, NOT_FOUND, UNAVAILABLE, WorkResult
from src.criteria import Api
from src.storage import (
    compare_runs,
    connect,
    fetch_cached,
    file_sha256,
    history,
    load_cached,
    save_decisions,
    save_result,
    start_run,
)


def make_api() -> Api:
    """Создаёт настройки API для тестов."""
    return Api(
        base_url="https://test.example",
        mailto="test@example.org",
        timeout=5.0,
        attempts=2,
        backoff=0.0,
        max_wait=0.0,
        concurrency=2,
    )


def test_save_result_and_load_cached(tmp_path) -> None:
    db_path = tmp_path / "test.db"

    with connect(db_path) as connection:
        save_result(
            connection,
            WorkResult(
                "d1",
                FOUND,
                {"title": ["Test publication"]},
                attempts=1,
            ),
        )
        save_result(
            connection,
            WorkResult("d2", NOT_FOUND, attempts=1),
        )
        save_result(
            connection,
            WorkResult("d3", UNAVAILABLE, attempts=3),
        )

        cached = load_cached(connection, ["d1", "d2", "d3"])

    assert set(cached) == {"d1", "d2"}
    assert cached["d1"].status == FOUND
    assert cached["d1"].work == {"title": ["Test publication"]}
    assert cached["d1"].attempts == 0
    assert cached["d2"].status == NOT_FOUND
    assert cached["d2"].attempts == 0
    assert "d3" not in cached


def test_fetch_cached_reuses_saved_results(tmp_path) -> None:
    api = make_api()
    db_path = tmp_path / "test.db"
    dois = ["d1", "d2"]

    with (
        connect(db_path) as connection,
        respx.mock(base_url=api.base_url) as router,
    ):
        route = router.get(url__regex=r".*/works/.*").mock(
            side_effect=[
                httpx.Response(200, json={"message": {"DOI": "d1"}}),
                httpx.Response(200, json={"message": {"DOI": "d2"}}),
            ]
        )

        first = asyncio.run(fetch_cached(connection, dois, api))
        second = asyncio.run(fetch_cached(connection, dois, api))

    assert [result.doi for result in first] == dois
    assert [result.doi for result in second] == dois
    assert all(result.status == FOUND for result in first)
    assert all(result.status == FOUND for result in second)
    assert route.call_count == 2


def test_fetch_cached_retries_unavailable_results(tmp_path) -> None:
    api = make_api()
    db_path = tmp_path / "test.db"
    dois = ["d1"]

    with (
        connect(db_path) as connection,
        respx.mock(base_url=api.base_url) as router,
    ):
        route = router.get("/works/d1").mock(return_value=httpx.Response(503))

        first = asyncio.run(fetch_cached(connection, dois, api))
        second = asyncio.run(fetch_cached(connection, dois, api))

    assert first[0].status == UNAVAILABLE
    assert second[0].status == UNAVAILABLE
    assert route.call_count == 2 * api.attempts


def test_file_sha256(tmp_path) -> None:
    path = tmp_path / "sample.txt"
    path.write_bytes(b"abc")

    digest = file_sha256(path)

    assert digest.startswith("ba7816bf")
    assert digest.endswith("20015ad")


def test_start_run_and_history(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    registry = tmp_path / "registry.csv"
    config = tmp_path / "criteria.toml"

    registry.write_text("doi,title\nd1,Test\n", encoding="utf-8")
    config.write_text("[criteria]\nyear_from = 2025\n", encoding="utf-8")

    with connect(db_path) as connection:
        first_run = start_run(
            connection,
            "registry-v1",
            registry,
            config,
        )
        second_run = start_run(
            connection,
            "registry-v1",
            registry,
            config,
        )

        decisions = pd.DataFrame(
            [
                {
                    "doi": "d1",
                    "decision": "подтверждена",
                    "reason": "",
                },
                {
                    "doi": "d2",
                    "decision": "не найдена в сервисе",
                    "reason": "сервис ответил 404",
                },
            ]
        )
        save_decisions(connection, first_run, decisions)

        result = history(connection)

    first = result.loc[result["id"] == first_run].iloc[0]

    assert second_run == first_run + 1
    assert first["confirmed"] == 1
    assert first["not_confirmed"] == 1
    assert len(result) == 2


def test_compare_runs_detects_changed_and_added_decisions(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    registry = tmp_path / "registry.csv"
    config = tmp_path / "criteria.toml"

    registry.write_text("doi,title\nd1,Test\n", encoding="utf-8")
    config.write_text("[criteria]\nyear_from = 2025\n", encoding="utf-8")

    with connect(db_path) as connection:
        first_run = start_run(connection, "v1", registry, config)
        second_run = start_run(connection, "v1", registry, config)

        save_decisions(
            connection,
            first_run,
            pd.DataFrame(
                [
                    {
                        "doi": "d1",
                        "decision": "подтверждена",
                        "reason": "",
                    },
                    {
                        "doi": "d2",
                        "decision": "не найдена в сервисе",
                        "reason": "404",
                    },
                    {
                        "doi": "d3",
                        "decision": "подтверждена",
                        "reason": "",
                    },
                ]
            ),
        )
        save_decisions(
            connection,
            second_run,
            pd.DataFrame(
                [
                    {
                        "doi": "d1",
                        "decision": "подтверждена",
                        "reason": "другая причина",
                    },
                    {
                        "doi": "d2",
                        "decision": "подтверждена",
                        "reason": "",
                    },
                    {
                        "doi": "d4",
                        "decision": "не найдена в сервисе",
                        "reason": "404",
                    },
                ]
            ),
        )

        changes = compare_runs(connection, first_run, second_run)

    assert set(changes["doi"]) == {"d2", "d3", "d4"}
    assert len(changes) == 3


def test_compare_runs_returns_empty_when_decisions_match(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    registry = tmp_path / "registry.csv"
    config = tmp_path / "criteria.toml"

    registry.write_text("doi,title\nd1,Test\n", encoding="utf-8")
    config.write_text("[criteria]\nyear_from = 2025\n", encoding="utf-8")

    decisions = pd.DataFrame(
        [
            {
                "doi": "d1",
                "decision": "подтверждена",
                "reason": "",
            },
            {
                "doi": "d2",
                "decision": "не найдена в сервисе",
                "reason": "404",
            },
        ]
    )

    with connect(db_path) as connection:
        first_run = start_run(connection, "v1", registry, config)
        second_run = start_run(connection, "v1", registry, config)

        save_decisions(connection, first_run, decisions)
        save_decisions(connection, second_run, decisions)

        changes = compare_runs(connection, first_run, second_run)

    assert changes.empty
