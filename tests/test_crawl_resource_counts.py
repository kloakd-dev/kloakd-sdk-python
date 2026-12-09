"""A crawl's resource counts (GAP-SDK-31).

Against kobe-scraper main 3ea9db55: ``CrawlStatusResponse.resource_bytes`` and
``blocked_requests`` (``modules/webgrph/router.py:197-198``) and the same two
on each page node's ``metadata`` (``NodeMetadata``, ``:112-113``, filled at
``:1426-1427``): maps of request category to number, null when not reported.
"""

from __future__ import annotations

from typing import Any

import pytest
import respx

from kloakd import AsyncKloakd, Kloakd
from kloakd.modules.webgrph import _node
from tests.conftest import ORG_PREFIX, TEST_BASE_URL, TEST_ORG_ID, mock_response

CRAWL = f"{TEST_BASE_URL}{ORG_PREFIX}/webgrph/crawl"

# ``outside_pages``: the crawl's requests outside its pages, on the status
# only (kobe-scraper a91d6788 ``modules/webgrph/module.py:1275``, GAP-R1W-425).
RESOURCE_BYTES = {
    "document": 52_340, "script": 310_200, "data": 4_100, "outside_pages": 34_909,
}
BLOCKED = {"images": 41, "fonts": 6, "tracking": 12}

STATUS: dict[str, Any] = {
    "crawl_id": "c1", "status": "completed", "organization_id": TEST_ORG_ID,
    "total_pages": 1, "max_depth_reached": 0, "artifact_id": None,
    "error": None, "graph_data": None,
    "resource_bytes": RESOURCE_BYTES, "blocked_requests": BLOCKED,
}
NODE: dict[str, Any] = {
    "id": "1", "url": "https://s.test/", "parent_url": None,
    "children_urls": [], "depth": 0, "category": "page",
    "classification_confidence": 0.0,
    "metadata": {
        "title": "Home", "fetch_status": "fetched",
        "resource_bytes": {"document": 52_340, "script": 310_200},
        "blocked_requests": {"images": 41},
    },
}
PAGES = {"crawl_id": "c1", "nodes": [NODE], "next_cursor": None, "total": 1}


@pytest.fixture
def client() -> Kloakd:
    return Kloakd(
        api_key="sk-test-k", organization_id=TEST_ORG_ID, base_url=TEST_BASE_URL
    )


@respx.mock
def test_the_crawl_result_and_its_pages_carry_the_counts(client: Kloakd) -> None:
    respx.get(f"{CRAWL}/c1").mock(return_value=mock_response(STATUS))
    respx.get(f"{CRAWL}/c1/pages").mock(return_value=mock_response(PAGES))
    crawl = client.webgrph.wait_for_crawl("c1", poll_interval=0.001)
    assert crawl.resource_bytes == RESOURCE_BYTES
    assert crawl.blocked_requests == BLOCKED
    page = crawl.pages[0]
    assert page.resource_bytes == {"document": 52_340, "script": 310_200}
    assert page.blocked_requests == {"images": 41}


@respx.mock
async def test_the_async_client_reads_them_too() -> None:
    aclient = AsyncKloakd(
        api_key="sk-test-k", organization_id=TEST_ORG_ID, base_url=TEST_BASE_URL
    )
    respx.get(f"{CRAWL}/c1").mock(return_value=mock_response(STATUS))
    respx.get(f"{CRAWL}/c1/pages").mock(return_value=mock_response(PAGES))
    crawl = await aclient.webgrph.wait_for_crawl("c1", poll_interval=0.001)
    assert crawl.resource_bytes == RESOURCE_BYTES
    assert crawl.blocked_requests == BLOCKED
    assert crawl.pages[0].blocked_requests == {"images": 41}


@respx.mock
def test_counts_not_reported_are_none(client: Kloakd) -> None:
    dropped = ("resource_bytes", "blocked_requests")
    bare = {k: v for k, v in STATUS.items() if k not in dropped}
    respx.get(f"{CRAWL}/c1").mock(
        return_value=mock_response({**bare, "resource_bytes": None})
    )
    respx.get(f"{CRAWL}/c1/pages").mock(
        return_value=mock_response(
            {**PAGES, "nodes": [{**NODE, "metadata": {"title": "Home"}}]}
        )
    )
    crawl = client.webgrph.wait_for_crawl("c1", poll_interval=0.001)
    assert (crawl.resource_bytes, crawl.blocked_requests) == (None, None)
    page = crawl.pages[0]
    assert (page.resource_bytes, page.blocked_requests) == (None, None)
    assert _node({"url": "https://s.test/b", "depth": 0}).resource_bytes is None
