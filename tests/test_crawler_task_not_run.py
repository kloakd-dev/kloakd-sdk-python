"""Fetchyr's 503 for a task no crawler ran (kobe-scraper
modules/fetchyr/router.py ``_not_run``, GAP-R1W-453): ``detail`` is an
object ``{"error": "crawler_task_not_run", "reason", "message"}``."""

from __future__ import annotations

from typing import Any, Callable

import pytest
import respx
from httpx import Response

from kloakd import ApiError, AsyncKloakd, CrawlerTaskNotRunError, Kloakd
from tests.conftest import ORG_PREFIX, TEST_BASE_URL, TEST_ORG_ID

BASE = f"{TEST_BASE_URL}{ORG_PREFIX}"


def _not_run(reason: str, message: str) -> Response:
    return Response(
        503,
        json={
            "detail": {
                "error": "crawler_task_not_run",
                "reason": reason,
                "message": message,
            }
        },
    )


CALLS: list[tuple[str, Callable[[Kloakd], Any]]] = [
    (
        "fetchyr/authenticate",
        lambda c: c.fetchyr.authenticate("acme", "https://example.com/login"),
    ),
    ("fetchyr/form/detect", lambda c: c.fetchyr.detect_forms("https://example.com/")),
    (
        "fetchyr/form/fill",
        lambda c: c.fetchyr.fill_form("https://example.com/", {"q": "x"}),
    ),
]


@pytest.mark.parametrize(("path", "call"), CALLS, ids=[p for p, _ in CALLS])
@respx.mock
def test_object_detail_reads_message_and_reason(
    client: Kloakd, path: str, call: Callable[[Kloakd], Any]
) -> None:
    route = respx.post(f"{BASE}/{path}").mock(
        return_value=_not_run(
            "no_crawler_free",
            "No crawler was free to run this request; try again shortly",
        )
    )
    with pytest.raises(CrawlerTaskNotRunError) as info:
        call(client)
    err = info.value
    assert isinstance(err, ApiError)
    assert err.status_code == 503
    assert err.code == "crawler_task_not_run"
    assert err.reason == "no_crawler_free"
    assert err.message == "No crawler was free to run this request; try again shortly"
    assert route.call_count == 1  # a POST: not sent again


@respx.mock
def test_string_detail_still_reads_as_text(client: Kloakd) -> None:
    respx.post(f"{BASE}/fetchyr/authenticate").mock(
        return_value=Response(
            503, json={"detail": "authenticate did not run on a crawler"}
        )
    )
    with pytest.raises(ApiError) as info:
        client.fetchyr.authenticate("acme", "https://example.com/login")
    assert not isinstance(info.value, CrawlerTaskNotRunError)
    assert info.value.status_code == 503
    assert (
        info.value.message
        == "KLOAKD API error 503: authenticate did not run on a crawler"
    )


@respx.mock
async def test_async_client_raises_the_same_error() -> None:
    client = AsyncKloakd(
        api_key="sk-test-key", organization_id=TEST_ORG_ID, base_url=TEST_BASE_URL
    )
    respx.post(f"{BASE}/fetchyr/form/detect").mock(
        return_value=_not_run(
            "episode_task_failed", "The request failed on the crawler"
        )
    )
    with pytest.raises(CrawlerTaskNotRunError) as info:
        await client.fetchyr.detect_forms("https://example.com/")
    assert (info.value.reason, info.value.message) == (
        "episode_task_failed",
        "The request failed on the crawler",
    )
