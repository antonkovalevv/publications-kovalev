"""Тесты клиента сервиса метаданных публикаций."""

import asyncio

import httpx
import pytest
import respx

from src.client import (
    FOUND,
    NOT_FOUND,
    UNAVAILABLE,
    Retryable,
    delay,
    fetch_all_async,
    fetch_work,
    parse_response,
)
from src.criteria import Api


@pytest.fixture
def api() -> Api:
    """Тестовые настройки API."""
    return Api(
        base_url="https://test.example",
        mailto="test@example.org",
        timeout=5.0,
        attempts=3,
        backoff=0.0,
        max_wait=0.0,
        concurrency=2,
    )


def response(
    status_code: int = 200,
    *,
    json: dict | None = None,
    headers: dict | None = None,
) -> httpx.Response:
    """Создаёт HTTP-ответ для теста."""
    return httpx.Response(
        status_code,
        json=json,
        headers=headers,
        request=httpx.Request("GET", "https://test.example/works/d1"),
    )


# parse_response


def test_parse_response_success() -> None:
    data = {"DOI": "10.1234/example", "title": ["Test"]}
    result = parse_response(response(200, json={"message": data}))
    assert result == data


def test_parse_response_not_found() -> None:
    assert parse_response(response(404)) is None


def test_parse_response_rate_limit() -> None:
    with pytest.raises(Retryable) as error:
        parse_response(response(429, headers={"Retry-After": "2"}))

    assert error.value.code == 429
    assert error.value.retry_after == 2.0


def test_parse_response_server_error() -> None:
    with pytest.raises(Retryable) as error:
        parse_response(response(503))

    assert error.value.code == 503


# delay


def test_delay_retry_after(api: Api) -> None:
    configured_api = api.model_copy(update={"max_wait": 4.0})
    assert delay(configured_api, Retryable(429, 2.0), 1) == 2.0


def test_delay_retry_after_is_capped(api: Api) -> None:
    limited_api = api.model_copy(update={"max_wait": 4.0})
    assert delay(limited_api, Retryable(429, 30.0), 1) == 4.0


def test_delay_exponential_backoff(api: Api) -> None:
    configured_api = api.model_copy(update={"backoff": 0.5, "max_wait": 4.0})

    assert delay(configured_api, Retryable(503, None), 1) == 0.5
    assert delay(configured_api, Retryable(503, None), 3) == 2.0


def test_delay_without_error(api: Api) -> None:
    configured_api = api.model_copy(update={"backoff": 0.5, "max_wait": 4.0})
    assert delay(configured_api, None, 5) == 4.0


# fetch_work


def test_fetch_work_success(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(
            return_value=httpx.Response(
                200, json={"message": {"title": ["Test"]}}
            )
        )

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == FOUND
    assert result.work == {"title": ["Test"]}
    assert result.attempts == 1
    assert route.call_count == 1


def test_fetch_work_not_found(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(return_value=httpx.Response(404))

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == NOT_FOUND
    assert result.attempts == 1
    assert route.call_count == 1


def test_fetch_work_retries_after_429(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "0"}),
                httpx.Response(200, json={"message": {"title": ["Test"]}}),
            ]
        )

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == FOUND
    assert result.attempts == 2
    assert route.call_count == 2


def test_fetch_work_retries_after_503(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(503),
                httpx.Response(200, json={"message": {"title": ["Test"]}}),
            ]
        )

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == FOUND
    assert result.attempts == 3
    assert route.call_count == 3


def test_fetch_work_unavailable_after_attempts(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(return_value=httpx.Response(503))

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == UNAVAILABLE
    assert result.attempts == api.attempts
    assert route.call_count == api.attempts


def test_fetch_work_retries_connection_error(api: Api) -> None:
    with respx.mock(base_url=api.base_url) as router:
        route = router.get("/works/d1").mock(
            side_effect=[
                httpx.ConnectError("connection failed"),
                httpx.Response(200, json={"message": {"title": ["Test"]}}),
            ]
        )

        with httpx.Client(base_url=api.base_url) as client:
            result = fetch_work(client, "d1", api)

    assert result.status == FOUND
    assert result.attempts == 2
    assert route.call_count == 2


# fetch_all_async


def test_fetch_all_async_order_and_concurrency(api: Api) -> None:
    dois = ["d1", "d2", "d3", "d4", "d5", "d6"]
    active = 0
    max_active = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, max_active

        active += 1
        max_active = max(max_active, active)

        try:
            await asyncio.sleep(0.01)
            doi = request.url.path.rsplit("/", 1)[-1]

            if doi == "d4":
                return httpx.Response(404)

            return httpx.Response(
                200,
                json={"message": {"DOI": doi}},
            )
        finally:
            active -= 1

    with respx.mock(base_url=api.base_url) as router:
        router.get(url__regex=r".*/works/.*").mock(side_effect=handler)
        results = asyncio.run(fetch_all_async(dois, api))

    assert [result.doi for result in results] == dois
    assert [result.status for result in results] == [
        FOUND,
        FOUND,
        FOUND,
        NOT_FOUND,
        FOUND,
        FOUND,
    ]
    assert max_active <= api.concurrency
    assert max_active == 2
