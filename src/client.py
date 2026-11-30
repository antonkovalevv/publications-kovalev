"""Обращение к сервису метаданных публикаций."""

import asyncio
import os
from dataclasses import dataclass
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
)

from src.criteria import Api

FOUND = "found"
NOT_FOUND = "not_found"
UNAVAILABLE = "unavailable"
MAILTO = "PUBLICATIONS_MAILTO"


@dataclass
class WorkResult:
    """Результат запроса сведений об одной публикации."""

    doi: str
    status: str
    work: dict[str, Any] | None = None
    attempts: int = 0


class Retryable(Exception):
    """Временный отказ сервиса, после которого нужен повтор."""

    def __init__(self, code: int, retry_after: float | None) -> None:
        super().__init__(f"сервис ответил {code}")
        self.code = code
        self.retry_after = retry_after


RETRY_ON = (Retryable, httpx.TransportError)


def headers(api: Api) -> dict[str, str]:
    """Заголовки запроса."""
    mailto = os.environ.get(MAILTO, api.mailto)
    return {"User-Agent": f"publications/0.1 (mailto:{mailto})"}


def make_client(api: Api) -> httpx.Client:
    """Создаёт синхронный HTTP-клиент."""
    return httpx.Client(
        base_url=api.base_url,
        timeout=api.timeout,
        headers=headers(api),
    )


def make_async_client(api: Api) -> httpx.AsyncClient:
    """Создаёт асинхронный HTTP-клиент."""
    return httpx.AsyncClient(
        base_url=api.base_url,
        timeout=api.timeout,
        headers=headers(api),
    )


def retry_after(response: httpx.Response) -> float | None:
    """Возвращает Retry-After в секундах."""
    value = response.headers.get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def parse_response(response: httpx.Response) -> dict[str, Any] | None:
    """Разбирает ответ сервиса."""
    if response.status_code == 404:
        return None

    if response.status_code == 429 or response.status_code >= 500:
        raise Retryable(
            response.status_code,
            retry_after(response),
        )

    response.raise_for_status()
    data: dict[str, Any] = response.json()["message"]
    return data


def delay(api: Api, error: BaseException | None, attempt: int) -> float:
    """Рассчитывает задержку перед повтором."""
    if isinstance(error, Retryable) and error.retry_after is not None:
        return min(error.retry_after, api.max_wait)

    return min(
        api.backoff * 2 ** (attempt - 1),
        api.max_wait,
    )


def retry_options(api: Api) -> dict[str, Any]:
    """Возвращает параметры повторных попыток."""

    def wait(state: RetryCallState) -> float:
        error = state.outcome.exception() if state.outcome else None
        return delay(api, error, state.attempt_number)

    return {
        "stop": stop_after_attempt(api.attempts),
        "wait": wait,
        "retry": retry_if_exception_type(RETRY_ON),
        "reraise": True,
    }


def fetch_work(client: httpx.Client, doi: str, api: Api) -> WorkResult:
    """Получает сведения об одной публикации с повторами."""
    attempts = 0

    def request() -> dict[str, Any] | None:
        nonlocal attempts
        attempts += 1
        response = client.get(f"/works/{doi}")
        return parse_response(response)

    try:
        work = Retrying(**retry_options(api))(request)
        if work is None:
            return WorkResult(doi, NOT_FOUND, None, attempts)
        return WorkResult(doi, FOUND, work, attempts)
    except RETRY_ON:
        return WorkResult(doi, UNAVAILABLE, None, attempts)


def fetch_all(dois: list[str], api: Api) -> list[WorkResult]:
    """Последовательно загружает сведения о публикациях."""
    with make_client(api) as client:
        return [fetch_work(client, doi, api) for doi in dois]


async def fetch_work_async(
    client: httpx.AsyncClient,
    doi: str,
    api: Api,
    limit: asyncio.Semaphore,
) -> WorkResult:
    """Асинхронно получает сведения об одной публикации."""
    attempts = 0

    async def request() -> dict[str, Any] | None:
        nonlocal attempts
        attempts += 1

        async with limit:
            response = await client.get(f"/works/{doi}")

        return parse_response(response)

    try:
        work: dict[str, Any] | None = await AsyncRetrying(
            **retry_options(api)
        )(request)
        if work is None:
            return WorkResult(doi, NOT_FOUND, None, attempts)
        return WorkResult(doi, FOUND, work, attempts)
    except RETRY_ON:
        return WorkResult(doi, UNAVAILABLE, None, attempts)


async def fetch_all_async(dois: list[str], api: Api) -> list[WorkResult]:
    """Асинхронно загружает публикации с ограничением параллелизма."""
    limit = asyncio.Semaphore(api.concurrency)

    async with make_async_client(api) as client:
        tasks = [fetch_work_async(client, doi, api, limit) for doi in dois]
        return await asyncio.gather(*tasks)


def service_available(api: Api) -> bool:
    """Проверяет доступность сервиса без повторов."""
    try:
        with make_client(api) as client:
            return client.get("/works", params={"rows": 0}).is_success
    except httpx.TransportError:
        return False
