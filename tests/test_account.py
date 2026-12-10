"""``whoami``, ``usage`` and ``from_api_key`` (0.8.1): a key holder learns
the organisation id the client needs, and the data used (SDK end-to-end
test, 10 Dec 2026)."""

from __future__ import annotations

import pytest
import respx

from kloakd import AsyncKloakd, AuthenticationError, Kloakd, Usage, WhoAmI
from tests.conftest import ORG_PREFIX, TEST_API_KEY, TEST_BASE_URL, TEST_ORG_ID, mock_response

WHOAMI = f"{TEST_BASE_URL}/api/v1/auth/whoami"
USAGE = f"{TEST_BASE_URL}{ORG_PREFIX}/activity/usage"

ME = {
    "organization_id": TEST_ORG_ID,
    "organization_slug": "acme-org",
    "organization_name": "Acme",
    "plan_tier": "pro",
    "entitled_modules": ["evadr", "webgrph"],
    "credential": "api_key",
}
USED = {
    "tier": "pro", "allowed": True, "reason": None,
    "period_start": "2026-12-04T22:34:20+00:00", "period_end": "2027-01-04T22:34:20+00:00",
    "gb_used": 0.000768, "gb_limit": 10.0, "gb_remaining": 9.999232, "gb_pct": 0.0,
    "topup_gb_remaining": 0.0, "logged_bytes": 768105, "attributed_bytes": 756085,
    "by_kind_bytes": {"crawl": 727459, "fetch": 12551},
    "by_proxy_type_bytes": {}, "by_day": [],
    "periods": [{"period_start": "2026-12-04T22:34:20+00:00", "period_end": "2027-01-04T22:34:20+00:00", "gb_used": 0.000768}],
}


@respx.mock
def test_whoami(client: Kloakd) -> None:
    route = respx.get(WHOAMI).mock(return_value=mock_response(ME))
    me = client.whoami()
    assert isinstance(me, WhoAmI)
    assert (me.organization_id, me.plan_tier, me.credential) == (TEST_ORG_ID, "pro", "api_key")
    assert me.entitled_modules == ["evadr", "webgrph"] and me.raw == ME
    assert route.calls.last.request.headers["Authorization"] == f"Bearer {TEST_API_KEY}"


@respx.mock
def test_usage(client: Kloakd) -> None:
    respx.get(USAGE).mock(return_value=mock_response(USED))
    used = client.usage()
    assert isinstance(used, Usage)
    assert used.gb_used == 0.000768 and used.gb_limit == 10.0 and used.allowed
    assert used.by_kind_bytes == {"crawl": 727459, "fetch": 12551}
    assert used.periods[0].gb_used == 0.000768


@respx.mock
def test_usage_without_a_limit_is_none(client: Kloakd) -> None:
    respx.get(USAGE).mock(return_value=mock_response({**USED, "gb_limit": None, "gb_remaining": None}))
    used = client.usage()
    assert used.gb_limit is None and used.gb_remaining is None


@respx.mock
def test_from_api_key_asks_whoami_without_an_organisation_header() -> None:
    route = respx.get(WHOAMI).mock(return_value=mock_response(ME))
    client = Kloakd.from_api_key(TEST_API_KEY, base_url=TEST_BASE_URL)
    assert client.organization_id == TEST_ORG_ID
    assert "X-Kloakd-Organization" not in route.calls.last.request.headers
    respx.get(USAGE).mock(return_value=mock_response(USED))
    client.usage()
    assert respx.calls.last.request.headers["X-Kloakd-Organization"] == TEST_ORG_ID


@respx.mock
def test_from_api_key_with_a_bad_key_raises_authentication_error() -> None:
    respx.get(WHOAMI).mock(return_value=mock_response({"detail": {"error": "invalid_api_key", "message": "Invalid API key"}}, 401))
    with pytest.raises(AuthenticationError):
        Kloakd.from_api_key("sk-live-nope", base_url=TEST_BASE_URL, max_retries=1)


def test_from_api_key_needs_a_key() -> None:
    with pytest.raises(ValueError):
        Kloakd.from_api_key(" ")


@respx.mock
async def test_async_whoami_usage_and_from_api_key() -> None:
    respx.get(WHOAMI).mock(return_value=mock_response(ME))
    respx.get(USAGE).mock(return_value=mock_response(USED))
    client = await AsyncKloakd.from_api_key(TEST_API_KEY, base_url=TEST_BASE_URL)
    assert client.organization_id == TEST_ORG_ID
    assert (await client.whoami()).plan_tier == "pro"
    assert (await client.usage()).gb_limit == 10.0
