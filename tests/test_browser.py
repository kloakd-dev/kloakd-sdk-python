"""Browser sessions and ``KloakdPage`` (0.9.0): each Playwright-like call is
one step of kobe-scraper's ``…/browser/sessions/{id}/actions``."""

from __future__ import annotations

import base64
import json

import pytest
import respx

from kloakd import (
    ApprovalRequiredError,
    AsyncKloakd,
    BrowserStepError,
    Kloakd,
    KloakdPage,
)
from kloakd import _browser
from tests.conftest import (
    ORG_PREFIX,
    TEST_API_KEY,
    TEST_BASE_URL,
    TEST_ORG_ID,
    mock_response,
)

SESSIONS = f"{TEST_BASE_URL}{ORG_PREFIX}/browser/sessions"
SID = "abc123"
LOOK = {"url": "https://shop.test/", "title": "Shop", "elements": [], "outline": ""}


def answer(**page):
    return mock_response({"ok": True, "page": {**LOOK, **page}})


@respx.mock
def test_page_opens_a_session_and_maps_playwright_calls_to_steps(
    client: Kloakd,
) -> None:
    opened = respx.post(SESSIONS).mock(
        return_value=mock_response(
            {"session_id": SID, "status": "ready", "page": LOOK}, 201
        )
    )
    acts = respx.post(f"{SESSIONS}/{SID}/actions").mock(return_value=answer())
    closed = respx.delete(f"{SESSIONS}/{SID}").mock(
        return_value=mock_response({"status": "closed"})
    )
    png = base64.b64encode(b"\x89PNG").decode()

    with client.browser.page("https://shop.test/", country="US") as page:
        assert isinstance(page, KloakdPage) and page.title() == "Shop"
        page.goto("https://shop.test/search")
        page.fill("input[name=q]", "oolong")
        page.type("#note", " please")
        page.click("text=Search")
        page.click(4)
        page.select_option("select#size", "Large")
        page.press("#q", "Enter")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        acts.mock(return_value=answer(screenshot=png))
        assert page.screenshot() == b"\x89PNG"
    assert json.loads(opened.calls.last.request.content) == {
        "start_url": "https://shop.test/",
        "country": "US",
    }
    sent = [json.loads(c.request.content) for c in acts.calls]
    assert sent == [
        {"action": "goto", "url": "https://shop.test/search"},
        {
            "action": "type",
            "selector": "input[name=q]",
            "text": "oolong",
            "clear": True,
        },
        {"action": "type", "selector": "#note", "text": " please", "clear": False},
        {"action": "click", "selector": "text=Search"},
        {"action": "click", "ref": 4},
        {"action": "select", "selector": "select#size", "value": "Large"},
        {"action": "type", "selector": "#q", "text": "", "clear": False},
        {"action": "press", "key": "Enter"},
        {"action": "press", "key": "Escape"},
        {"action": "wait", "seconds": 0.5},
        {"action": "observe", "screenshot": True},
    ]
    assert closed.called


@respx.mock
def test_a_failed_step_raises_and_an_approval_names_its_id(client: Kloakd) -> None:
    respx.post(SESSIONS).mock(
        return_value=mock_response(
            {"session_id": SID, "status": "ready", "page": LOOK}, 201
        )
    )
    acts = respx.post(f"{SESSIONS}/{SID}/actions").mock(
        return_value=mock_response(
            {
                "ok": False,
                "error": "no element matches '#gone' on the page now",
                "page": LOOK,
            }
        )
    )
    page = client.browser.page()
    with pytest.raises(BrowserStepError, match="no element matches"):
        page.click("#gone")
    acts.mock(
        return_value=mock_response(
            {
                "ok": False,
                "needs_approval": {"approval_id": "ap1", "kind": "delete"},
                "page": LOOK,
            }
        )
    )
    with pytest.raises(ApprovalRequiredError) as needs:
        page.click("text=Delete account")
    assert needs.value.approval_id == "ap1" and needs.value.code == "needs_approval"
    acts.mock(return_value=answer())
    out = client.browser.step(
        SID, "click", selector="text=Delete account", approval_id="ap1"
    )
    assert out["ok"] is True
    assert json.loads(acts.calls.last.request.content)["approval_id"] == "ap1"


@respx.mock
def test_open_waits_for_a_browser_still_starting(client: Kloakd, monkeypatch) -> None:
    monkeypatch.setattr(_browser, "POLL_S", 0)
    respx.post(SESSIONS).mock(
        return_value=mock_response(
            {"session_id": SID, "status": "starting", "connect_url": "wss://x"}, 202
        )
    )
    respx.get(f"{SESSIONS}/{SID}").mock(
        side_effect=[
            mock_response({"session_id": SID, "status": "starting"}),
            mock_response({"session_id": SID, "status": "ready", "page": LOOK}),
        ]
    )
    state = client.browser.open(cdp=True)
    assert state["status"] == "ready" and state["connect_url"] == "wss://x"


@respx.mock
async def test_the_async_page_does_the_same() -> None:
    client = AsyncKloakd(
        api_key=TEST_API_KEY, organization_id=TEST_ORG_ID, base_url=TEST_BASE_URL
    )
    respx.post(SESSIONS).mock(
        return_value=mock_response(
            {"session_id": SID, "status": "ready", "page": LOOK}, 201
        )
    )
    acts = respx.post(f"{SESSIONS}/{SID}/actions").mock(
        return_value=answer(title="Found")
    )
    closed = respx.delete(f"{SESSIONS}/{SID}").mock(return_value=mock_response({}))
    async with await client.browser.page("https://shop.test/") as page:
        await page.fill("#q", "tea")
        await page.click("text=Go")
        assert await page.title() == "Found"
    assert [json.loads(c.request.content)["action"] for c in acts.calls] == [
        "type",
        "click",
    ]
    assert closed.called
