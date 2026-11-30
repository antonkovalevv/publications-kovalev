"""Хранилище SQLite: ответы сервиса (кэш) и история запусков."""

import json
import sqlite3
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pandas as pd

from src.client import (
    FOUND,
    NOT_FOUND,
    UNAVAILABLE,
    WorkResult,
    fetch_all_async,
)
from src.criteria import Api

SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    doi TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    body TEXT,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    registry_sha256 TEXT NOT NULL,
    config_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    run_id INTEGER NOT NULL REFERENCES runs (id),
    doi TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (run_id, doi)
);
"""


def now() -> str:
    """Текущее время с часовым поясом."""
    return datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    """Открывает базу данных и создаёт таблицы, если их нет."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    return connection


def save_result(
    connection: sqlite3.Connection,
    result: WorkResult,
) -> None:
    """Сохраняет ответ; недоступность сервиса не кэшируется."""
    if result.status == UNAVAILABLE:
        return

    if result.status not in (FOUND, NOT_FOUND):
        raise ValueError(f"Неизвестный статус результата: {result.status}")

    body = (
        json.dumps(result.work, ensure_ascii=False)
        if result.work is not None
        else None
    )

    connection.execute(
        """
        INSERT INTO responses (doi, status, body, fetched_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(doi) DO UPDATE SET
            status = excluded.status,
            body = excluded.body,
            fetched_at = excluded.fetched_at
        """,
        (result.doi, result.status, body, now()),
    )
    connection.commit()


def load_cached(
    connection: sqlite3.Connection,
    dois: list[str],
) -> dict[str, WorkResult]:
    """Загружает сохранённые ответы для списка DOI."""
    if not dois:
        return {}

    placeholders = ", ".join("?" for _ in dois)
    rows = connection.execute(
        f"""
        SELECT doi, status, body
        FROM responses
        WHERE doi IN ({placeholders})
        """,
        dois,
    ).fetchall()

    cached: dict[str, WorkResult] = {}
    for doi, status, body in rows:
        work = json.loads(body) if body is not None else None
        cached[doi] = WorkResult(
            doi=doi,
            status=status,
            work=work,
            attempts=0,
        )

    return cached


async def fetch_cached(
    connection: sqlite3.Connection,
    dois: list[str],
    api: Api,
) -> list[WorkResult]:
    """Берёт ответы из кэша, недостающие загружает с сервера."""
    cached = load_cached(connection, dois)
    missing_dois = [doi for doi in dois if doi not in cached]

    if missing_dois:
        fetched = await fetch_all_async(missing_dois, api)
        for result in fetched:
            save_result(connection, result)
            cached[result.doi] = result

    return [cached[doi] for doi in dois]


def file_sha256(path: Path) -> str:
    """Вычисляет SHA-256 содержимого файла."""
    digest = sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def start_run(
    connection: sqlite3.Connection,
    registry_version: str,
    registry: Path,
    config: Path,
) -> int:
    """Записывает запуск и возвращает его номер."""
    cursor = connection.execute(
        """
        INSERT INTO runs (
            started_at,
            registry_version,
            registry_sha256,
            config_sha256
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            now(),
            registry_version,
            file_sha256(registry),
            file_sha256(config),
        ),
    )
    connection.commit()
    if cursor.lastrowid is None:
        raise RuntimeError("Не удалось получить номер запуска")
    return cursor.lastrowid


def save_decisions(
    connection: sqlite3.Connection,
    run_id: int,
    decisions: pd.DataFrame,
) -> None:
    """Сохраняет решения запуска."""
    required = {"doi", "decision", "reason"}
    if not required.issubset(decisions.columns):
        raise ValueError("В таблице решений нужны doi, decision и reason")

    rows = [
        (run_id, str(row.doi), str(row.decision), str(row.reason))
        for row in decisions[["doi", "decision", "reason"]].itertuples(
            index=False
        )
    ]

    connection.executemany(
        """
        INSERT OR REPLACE INTO decisions (run_id, doi, decision, reason)
        VALUES (?, ?, ?, ?)
        """,
        rows,
    )
    connection.commit()


def history(connection: sqlite3.Connection) -> pd.DataFrame:
    """Возвращает историю запусков с числом подтверждённых публикаций."""
    confirmed = "подтверждена"

    query = """
        SELECT r.id, r.started_at, r.registry_version,
               substr(r.registry_sha256, 1, 12) AS registry_sha256,
               substr(r.config_sha256, 1, 12) AS config_sha256,
               sum(d.decision = ?) AS confirmed,
               sum(d.decision <> ?) AS not_confirmed
        FROM runs AS r LEFT JOIN decisions AS d ON d.run_id = r.id
        GROUP BY r.id ORDER BY r.id
    """
    return pd.read_sql_query(
        query,
        connection,
        params=(confirmed, confirmed),
    )


def run_info(connection: sqlite3.Connection, run_id: int) -> pd.Series:
    """Возвращает сведения об одном запуске."""
    runs = pd.read_sql_query(
        "SELECT * FROM runs WHERE id = ?",
        connection,
        params=(run_id,),
    )
    if runs.empty:
        raise ValueError(f"Запуск {run_id} не найден")
    return runs.iloc[0]


def last_run(connection: sqlite3.Connection) -> int | None:
    """Возвращает номер последнего запуска."""
    row = connection.execute("SELECT max(id) FROM runs").fetchone()
    return None if row[0] is None else int(row[0])


def run_decisions(
    connection: sqlite3.Connection,
    run_id: int,
) -> pd.DataFrame:
    """Возвращает решения по публикациям одного запуска."""
    return pd.read_sql_query(
        """
        SELECT doi, decision, reason
        FROM decisions
        WHERE run_id = ?
        """,
        connection,
        params=(run_id,),
    )


def compare_runs(
    connection: sqlite3.Connection,
    first: int,
    second: int,
) -> pd.DataFrame:
    """Возвращает публикации с различающимися решениями двух запусков."""
    first_decisions = run_decisions(connection, first).rename(
        columns={
            "decision": "decision_first",
            "reason": "reason_first",
        }
    )
    second_decisions = run_decisions(connection, second).rename(
        columns={
            "decision": "decision_second",
            "reason": "reason_second",
        }
    )

    comparison = first_decisions.merge(
        second_decisions,
        on="doi",
        how="outer",
    )

    changed = comparison["decision_first"].ne(comparison["decision_second"])
    return comparison.loc[changed].reset_index(drop=True)
