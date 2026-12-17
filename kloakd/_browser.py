"""Browser sessions, and a Playwright-like page over them (0.9.0).

A browser session is a real browser on Kloakd's crawlers, through a
residential exit, that you drive one step at a time
(kobe-scraper ``api/v1/browser_sessions.py``,
``POST/GET/DELETE …/browser/sessions[/{id}][/actions]``).

``client.browser.page(...)`` opens one and returns a ``KloakdPage``: the
common calls of a Playwright ``Page`` (``goto``, ``click``, ``fill``,
``type``, ``press``, ``select_option``, ``title``, ``url``,
``screenshot``, ``go_back``, ``wait_for_timeout``, ``close``), so moving a
script off its own Playwright is mostly an import change. Each call is one
Kloakd step: Kloakd's own browser does the work and sends none of the
commands bot checks detect in a client's own CDP connection.

    from kloakd import Kloakd

    client = Kloakd.from_api_key("sk_live_...")
    with client.browser.page("https://example.com") as page:
        page.fill("input[name=q]", "oolong")
        page.click("text=Search")
        print(page.title())
"""

from __future__ import annotations

import asyncio
import base64
import time
from typing import Any, Dict, List, Optional

from kloakd.errors import KloakdError
from kloakd.modules._ops import compact, seg

SESSIONS = "browser/sessions"
OPEN_WAIT_S = 120.0  # how long ``open`` waits for a browser still starting
POLL_S = 2.0


class BrowserStepError(KloakdError):
    """A step the browser could not do (``ok: false``): the element was
    not there, a page refused, a robots.txt stop. ``page`` is the look
    after it, when the API sent one."""

    def __init__(self, message: str, page: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, status_code=None, code="step_failed")
        self.page = page or {}


class ApprovalRequiredError(BrowserStepError):
    """The step pays or deletes, so a person must approve it first in the
    Kloakd dashboard (Browser sessions). Send the same step again with
    ``approval_id`` once approved."""

    def __init__(
        self, approval: Dict[str, Any], page: Optional[Dict[str, Any]]
    ) -> None:
        kind = approval.get("kind") or "this step"
        super().__init__(
            f"{kind} needs a person's approval in the Kloakd dashboard "
            f"(approval {approval.get('approval_id')})",
            page,
        )
        self.code = "needs_approval"
        self.approval_id = str(approval.get("approval_id") or "")
        self.approval = approval


class SignInRequiredError(BrowserStepError):
    """A ``sign_in`` step is waiting for a person to sign in privately: they
    type the username and password, or the one-time code, in the Kloakd
    dashboard (Browser sessions) or at ``sign_in_url`` (a one-time link,
    when the step asked for ``link=True``). Kloakd types it into the page;
    the values never reach your code. Call ``sign_in`` again with
    ``sign_in_id`` to wait more."""

    def __init__(self, out: Dict[str, Any]) -> None:
        asked = out.get("needs_sign_in") or {}
        where = out.get("sign_in_url") or "the Kloakd dashboard"
        super().__init__(
            f"waiting for a person to sign in to {asked.get('domain') or 'the site'} "
            f"at {where} (sign-in {asked.get('sign_in_id')})",
            out.get("page"),
        )
        self.code = "needs_sign_in"
        self.sign_in_id = str(asked.get("sign_in_id") or "")
        self.sign_in = asked
        self.sign_in_url: Optional[str] = out.get("sign_in_url")
        self.link_expires_at: Optional[int] = out.get("link_expires_at")


def _sign_in_args(
    kind: str, sign_in_id: Optional[str], wait_s: Optional[float], link: bool
) -> Dict[str, Any]:
    if kind not in ("password", "code"):
        raise ValueError('kind is "password" or "code"')
    args: Dict[str, Any] = {"wait_s": wait_s, "link": link or None}
    if sign_in_id:
        args["sign_in_id"] = sign_in_id
    else:
        args["kind"] = kind
    return args


def _open_body(start_url: Optional[str], options: Dict[str, Any]) -> Dict[str, Any]:
    return compact({"start_url": start_url, **options})


def _checked(result: Any) -> Dict[str, Any]:
    """A step's answer, raising when the step did not happen."""
    out = result if isinstance(result, dict) else {}
    if out.get("ok") is False:
        if out.get("needs_approval"):
            raise ApprovalRequiredError(out["needs_approval"], out.get("page"))
        if out.get("needs_sign_in"):
            raise SignInRequiredError(out)
        raise BrowserStepError(
            str(out.get("error") or "the step failed"), out.get("page")
        )
    return out


def _step_body(
    action: str, selector: Optional[str], args: Dict[str, Any]
) -> Dict[str, Any]:
    body: Dict[str, Any] = {"action": action, **compact(args)}
    if selector is not None:
        if isinstance(selector, int):
            body["ref"] = selector
        else:
            body["selector"] = selector
    return body


class BrowserNamespace:
    """``client.browser``: open, drive and close browser sessions."""

    def __init__(self, transport: Any) -> None:
        self._t = transport

    def open(
        self,
        start_url: Optional[str] = None,
        *,
        wait_s: float = OPEN_WAIT_S,
        **options: Any,
    ) -> Dict[str, Any]:
        """Open a session (``POST …/browser/sessions``) and wait until it is
        ready. ``options`` are the API's: ``country``, ``idle_s``,
        ``deadline_s``, ``auto_dismiss``, ``session_artifact_id``,
        ``cdp``, ``cdp_protected``..."""
        state = self._t.request(
            "POST", SESSIONS, json_body=_open_body(start_url, options)
        )
        end = time.monotonic() + wait_s
        while state.get("status") == "starting" and time.monotonic() < end:
            time.sleep(POLL_S)
            state = self.get(state["session_id"]) | {
                k: v for k, v in state.items() if k.startswith("connect_")
            }
        return state

    def get(self, session_id: str) -> Dict[str, Any]:
        return self._t.request("GET", f"{SESSIONS}/{seg(session_id)}")

    def step(self, session_id: str, action: str, **args: Any) -> Dict[str, Any]:
        """One step (``POST …/{id}/actions``): ``observe``, ``goto``,
        ``click``, ``type``, ``press``, ``scroll``, ``select``, ``back``,
        ``wait``. Returns the answer with the new look under ``page``;
        raises ``BrowserStepError`` (or ``ApprovalRequiredError``)."""
        selector = args.pop("selector", None)
        return _checked(
            self._t.request(
                "POST",
                f"{SESSIONS}/{seg(session_id)}/actions",
                json_body=_step_body(action, selector, args),
            )
        )

    def sign_in(
        self,
        session_id: str,
        kind: str = "password",
        *,
        sign_in_id: Optional[str] = None,
        wait_s: Optional[float] = None,
        link: bool = False,
    ) -> Dict[str, Any]:
        """Have a person sign in privately at the page's sign-in form
        (``kind="password"``) or one-time-code prompt (``kind="code"``).
        Returns the answer with ``signed_in`` (which fields were filled,
        never a value) and the new look. Raises ``SignInRequiredError``
        while no one has answered: show its ``sign_in_url`` (with
        ``link=True``) or point the person to the dashboard, then call
        again with ``sign_in_id=err.sign_in_id``."""
        return self.step(
            session_id, "sign_in", **_sign_in_args(kind, sign_in_id, wait_s, link)
        )

    def save_login(self, session_id: str, url: Optional[str] = None) -> Dict[str, Any]:
        """Keep the session's sign-in for the site (``url``, else the
        page's) as a saved login; returns ``saved_login`` with its
        ``session_artifact_id`` for ``open(session_artifact_id=...)``."""
        return self.step(session_id, "save_login", url=url)["saved_login"]

    def close(self, session_id: str) -> Dict[str, Any]:
        return self._t.request("DELETE", f"{SESSIONS}/{seg(session_id)}")

    def page(self, start_url: Optional[str] = None, **options: Any) -> "KloakdPage":
        """Open a session and return it as a ``KloakdPage``."""
        state = self.open(start_url, **options)
        return KloakdPage(self, state)


class _Keyboard:
    def __init__(self, page: "KloakdPage") -> None:
        self._page = page

    def press(self, key: str) -> None:
        self._page._step("press", key=key)


class KloakdPage:
    """A Kloakd browser session with the common calls of a Playwright
    ``Page``. A selector is a Playwright selector (CSS, ``text=``,
    ``xpath=``, ``role=``); an ``int`` is an element number from ``look``."""

    def __init__(self, browser: BrowserNamespace, state: Dict[str, Any]) -> None:
        self._browser = browser
        self.session_id = str(state["session_id"])
        self.state = state
        self.look: Dict[str, Any] = state.get("page") or {}
        self.keyboard = _Keyboard(self)

    def _step(self, action: str, selector: Any = None, **args: Any) -> Dict[str, Any]:
        out = self._browser.step(self.session_id, action, selector=selector, **args)
        self.look = out.get("page") or self.look
        return out

    # navigation
    def goto(self, url: str, **_: Any) -> Dict[str, Any]:
        """Go to ``url``; returns the new look (``url``, ``title``,
        ``elements``, ``outline``)."""
        return self._step("goto", url=url)["page"]

    def go_back(self, **_: Any) -> Dict[str, Any]:
        return self._step("back")["page"]

    def reload(self, **_: Any) -> Dict[str, Any]:
        return self.goto(self.url)

    # acting
    def click(self, selector: Any, **_: Any) -> None:
        self._step("click", selector)

    def fill(self, selector: Any, value: str, **_: Any) -> None:
        """Clear the field, then type ``value`` into it."""
        self._step("type", selector, text=value, clear=True)

    def type(self, selector: Any, text: str, **_: Any) -> None:
        """Type ``text`` after what the field holds."""
        self._step("type", selector, text=text, clear=False)

    def press(self, selector: Any, key: str, **_: Any) -> None:
        """Focus the element (a click into it), then press ``key``."""
        self._step("type", selector, text="", clear=False)
        self._step("press", key=key)

    def select_option(self, selector: Any, value: str, **_: Any) -> List[str]:
        """Choose the option with this label (or value)."""
        self._step("select", selector, value=value)
        return [value]

    def scroll(self, direction: str = "down", selector: Any = None) -> None:
        self._step("scroll", selector, direction=direction)

    def wait_for_timeout(self, timeout_ms: float) -> None:
        self._step("wait", seconds=max(0.1, timeout_ms / 1000.0))

    # reading
    @property
    def url(self) -> str:
        return str(self.look.get("url") or "")

    def title(self) -> str:
        return str(self.look.get("title") or "")

    def text(self) -> str:
        """The page's visible text as Markdown."""
        return str(self._step("observe", markdown=True)["page"].get("markdown") or "")

    def screenshot(self, path: Optional[str] = None, **_: Any) -> bytes:
        """The viewport as PNG bytes; written to ``path`` when given."""
        shot = self._step("observe", screenshot=True)["page"].get("screenshot") or ""
        png = base64.b64decode(shot)
        if path:
            with open(path, "wb") as f:
                f.write(png)
        return png

    def observe(self) -> Dict[str, Any]:
        """Look again: the page's numbered elements and outline."""
        return self._step("observe")["page"]

    # signing in
    def sign_in(
        self,
        kind: str = "password",
        *,
        sign_in_id: Optional[str] = None,
        wait_s: Optional[float] = None,
        link: bool = False,
    ) -> Dict[str, Any]:
        """``client.browser.sign_in`` for this page; returns ``signed_in``."""
        return self._step(
            "sign_in", **_sign_in_args(kind, sign_in_id, wait_s, link)
        )["signed_in"]

    def save_login(self, url: Optional[str] = None) -> Dict[str, Any]:
        """``client.browser.save_login`` for this page."""
        return self._step("save_login", url=url)["saved_login"]

    # ending
    def close(self) -> None:
        self._browser.close(self.session_id)

    def __enter__(self) -> "KloakdPage":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class AsyncBrowserNamespace:
    """``client.browser`` on ``AsyncKloakd``."""

    def __init__(self, transport: Any) -> None:
        self._t = transport

    async def open(
        self,
        start_url: Optional[str] = None,
        *,
        wait_s: float = OPEN_WAIT_S,
        **options: Any,
    ) -> Dict[str, Any]:
        state = await self._t.request(
            "POST", SESSIONS, json_body=_open_body(start_url, options)
        )
        end = time.monotonic() + wait_s
        while state.get("status") == "starting" and time.monotonic() < end:
            await asyncio.sleep(POLL_S)
            state = (await self.get(state["session_id"])) | {
                k: v for k, v in state.items() if k.startswith("connect_")
            }
        return state

    async def get(self, session_id: str) -> Dict[str, Any]:
        return await self._t.request("GET", f"{SESSIONS}/{seg(session_id)}")

    async def step(self, session_id: str, action: str, **args: Any) -> Dict[str, Any]:
        selector = args.pop("selector", None)
        return _checked(
            await self._t.request(
                "POST",
                f"{SESSIONS}/{seg(session_id)}/actions",
                json_body=_step_body(action, selector, args),
            )
        )

    async def sign_in(
        self,
        session_id: str,
        kind: str = "password",
        *,
        sign_in_id: Optional[str] = None,
        wait_s: Optional[float] = None,
        link: bool = False,
    ) -> Dict[str, Any]:
        return await self.step(
            session_id, "sign_in", **_sign_in_args(kind, sign_in_id, wait_s, link)
        )

    async def save_login(
        self, session_id: str, url: Optional[str] = None
    ) -> Dict[str, Any]:
        return (await self.step(session_id, "save_login", url=url))["saved_login"]

    async def close(self, session_id: str) -> Dict[str, Any]:
        return await self._t.request("DELETE", f"{SESSIONS}/{seg(session_id)}")

    async def page(
        self, start_url: Optional[str] = None, **options: Any
    ) -> "AsyncKloakdPage":
        state = await self.open(start_url, **options)
        return AsyncKloakdPage(self, state)


class _AsyncKeyboard:
    def __init__(self, page: "AsyncKloakdPage") -> None:
        self._page = page

    async def press(self, key: str) -> None:
        await self._page._step("press", key=key)


class AsyncKloakdPage:
    """``KloakdPage`` for ``AsyncKloakd``: the same calls, awaited, as
    Playwright's async API."""

    def __init__(self, browser: AsyncBrowserNamespace, state: Dict[str, Any]) -> None:
        self._browser = browser
        self.session_id = str(state["session_id"])
        self.state = state
        self.look: Dict[str, Any] = state.get("page") or {}
        self.keyboard = _AsyncKeyboard(self)

    async def _step(
        self, action: str, selector: Any = None, **args: Any
    ) -> Dict[str, Any]:
        out = await self._browser.step(
            self.session_id, action, selector=selector, **args
        )
        self.look = out.get("page") or self.look
        return out

    async def goto(self, url: str, **_: Any) -> Dict[str, Any]:
        return (await self._step("goto", url=url))["page"]

    async def go_back(self, **_: Any) -> Dict[str, Any]:
        return (await self._step("back"))["page"]

    async def reload(self, **_: Any) -> Dict[str, Any]:
        return await self.goto(self.url)

    async def click(self, selector: Any, **_: Any) -> None:
        await self._step("click", selector)

    async def fill(self, selector: Any, value: str, **_: Any) -> None:
        await self._step("type", selector, text=value, clear=True)

    async def type(self, selector: Any, text: str, **_: Any) -> None:
        await self._step("type", selector, text=text, clear=False)

    async def press(self, selector: Any, key: str, **_: Any) -> None:
        await self._step("type", selector, text="", clear=False)
        await self._step("press", key=key)

    async def select_option(self, selector: Any, value: str, **_: Any) -> List[str]:
        await self._step("select", selector, value=value)
        return [value]

    async def scroll(self, direction: str = "down", selector: Any = None) -> None:
        await self._step("scroll", selector, direction=direction)

    async def wait_for_timeout(self, timeout_ms: float) -> None:
        await self._step("wait", seconds=max(0.1, timeout_ms / 1000.0))

    @property
    def url(self) -> str:
        return str(self.look.get("url") or "")

    async def title(self) -> str:
        return str(self.look.get("title") or "")

    async def text(self) -> str:
        return str(
            (await self._step("observe", markdown=True))["page"].get("markdown") or ""
        )

    async def screenshot(self, path: Optional[str] = None, **_: Any) -> bytes:
        shot = (await self._step("observe", screenshot=True))["page"].get(
            "screenshot"
        ) or ""
        png = base64.b64decode(shot)
        if path:
            with open(path, "wb") as f:
                f.write(png)
        return png

    async def observe(self) -> Dict[str, Any]:
        return (await self._step("observe"))["page"]

    async def sign_in(
        self,
        kind: str = "password",
        *,
        sign_in_id: Optional[str] = None,
        wait_s: Optional[float] = None,
        link: bool = False,
    ) -> Dict[str, Any]:
        return (
            await self._step(
                "sign_in", **_sign_in_args(kind, sign_in_id, wait_s, link)
            )
        )["signed_in"]

    async def save_login(self, url: Optional[str] = None) -> Dict[str, Any]:
        return (await self._step("save_login", url=url))["saved_login"]

    async def close(self) -> None:
        await self._browser.close(self.session_id)

    async def __aenter__(self) -> "AsyncKloakdPage":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()
