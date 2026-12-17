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
    AsyncKloakdPage,
    BrowserStepError,
    Kloakd,
    KloakdPage,
    SignInRequiredError,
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


ASKED = {
    "sign_in_id": "si_1",
    "status": "pending",
    "kind": "password",
    "fields": ["username", "password"],
    "url": "https://acme.test/login",
    "domain": "acme.test",
}


@respx.mock
def test_sign_in_waits_for_a_person_then_returns_what_was_filled(
    client: Kloakd,
) -> None:
    """kobe-scraper private_sign_in.run_sign_in: ``needs_sign_in`` while no
    one has answered (with the one-time link when asked), ``signed_in``
    after; the values never pass through the SDK."""
    acts = respx.post(f"{SESSIONS}/{SID}/actions").mock(
        side_effect=[
            mock_response(
                {
                    "ok": False,
                    "error": "waiting for a person to sign in",
                    "needs_sign_in": ASKED,
                    "sign_in_url": "https://app.kloakd.dev/sign-in/si_1#token=t",
                    "link_expires_at": 1_800_000_000,
                    "page": LOOK,
                }
            ),
            mock_response(
                {
                    "ok": True,
                    "signed_in": {
                        "sign_in_id": "si_1",
                        "kind": "password",
                        "username": True,
                        "password": True,
                        "submitted": True,
                    },
                    "page": {**LOOK, "title": "Account"},
                }
            ),
        ]
    )
    page = KloakdPage(client.browser, {"session_id": SID, "page": LOOK})
    with pytest.raises(SignInRequiredError) as err:
        page.sign_in(link=True, wait_s=30)
    e = err.value
    assert isinstance(e, BrowserStepError) and e.code == "needs_sign_in"
    assert e.sign_in_id == "si_1" and e.sign_in["domain"] == "acme.test"
    assert e.sign_in_url.startswith("https://app.kloakd.dev/sign-in/si_1#")
    assert e.link_expires_at == 1_800_000_000
    assert "acme.test" in str(e)

    done = page.sign_in(sign_in_id=e.sign_in_id)
    assert done["password"] is True and page.title() == "Account"
    sent = [json.loads(c.request.content) for c in acts.calls]
    assert sent == [
        {"action": "sign_in", "kind": "password", "wait_s": 30, "link": True},
        {"action": "sign_in", "sign_in_id": "si_1"},
    ]


@respx.mock
def test_sign_in_for_a_code_and_save_login(client: Kloakd) -> None:
    acts = respx.post(f"{SESSIONS}/{SID}/actions").mock(
        side_effect=[
            mock_response(
                {"ok": True, "signed_in": {"sign_in_id": "si_2", "code": True}, "page": LOOK}
            ),
            mock_response(
                {
                    "ok": True,
                    "saved_login": {"session_artifact_id": "art_9", "domain": "acme.test"},
                    "page": LOOK,
                }
            ),
        ]
    )
    out = client.browser.sign_in(SID, "code")
    assert out["signed_in"]["code"] is True
    saved = client.browser.save_login(SID, url="https://acme.test/home")
    assert saved["session_artifact_id"] == "art_9"
    sent = [json.loads(c.request.content) for c in acts.calls]
    assert sent == [
        {"action": "sign_in", "kind": "code"},
        {"action": "save_login", "url": "https://acme.test/home"},
    ]
    with pytest.raises(ValueError):
        client.browser.sign_in(SID, "sms")


@respx.mock
async def test_the_async_page_signs_in_and_saves_the_login() -> None:
    client = AsyncKloakd(
        api_key=TEST_API_KEY, organization_id=TEST_ORG_ID, base_url=TEST_BASE_URL
    )
    respx.post(f"{SESSIONS}/{SID}/actions").mock(
        side_effect=[
            mock_response({"ok": False, "needs_sign_in": ASKED, "page": LOOK}),
            mock_response({"ok": True, "signed_in": {"sign_in_id": "si_1"}, "page": LOOK}),
            mock_response(
                {"ok": True, "saved_login": {"session_artifact_id": "art_1"}, "page": LOOK}
            ),
        ]
    )
    page = AsyncKloakdPage(client.browser, {"session_id": SID, "page": LOOK})
    with pytest.raises(SignInRequiredError) as err:
        await page.sign_in()
    assert err.value.sign_in_url is None and "Kloakd dashboard" in str(err.value)
    assert (await page.sign_in(sign_in_id="si_1"))["sign_in_id"] == "si_1"
    assert (await page.save_login())["session_artifact_id"] == "art_1"
