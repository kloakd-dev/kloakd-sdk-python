"""Who a key acts for and what it has used: ``GET /api/v1/auth/whoami``
(kobe-scraper kernel/whoami_router.py) and ``GET activity/usage``
(kernel/activity_router.py ``usage_summary``)."""

from __future__ import annotations

from typing import Any, Optional

from kloakd.models import Usage, UsagePeriod, WhoAmI
from kloakd.modules._ops import Op, _Op, as_dict

WHOAMI_PATH = "api/v1/auth/whoami"


def _float_or_none(value: Any) -> Optional[float]:
    return float(value) if value is not None else None


def _whoami(body: Any) -> WhoAmI:
    raw = as_dict(body)
    return WhoAmI(
        organization_id=str(raw.get("organization_id") or ""),
        organization_slug=raw.get("organization_slug"),
        organization_name=raw.get("organization_name"),
        plan_tier=str(raw.get("plan_tier") or ""),
        entitled_modules=[str(m) for m in raw.get("entitled_modules") or []],
        credential=str(raw.get("credential") or ""),
        raw=raw,
    )


def _usage(body: Any) -> Usage:
    raw = as_dict(body)
    periods = [
        UsagePeriod(
            period_start=p.get("period_start"),
            period_end=p.get("period_end"),
            gb_used=float(p.get("gb_used") or 0.0),
        )
        for p in raw.get("periods") or []
        if isinstance(p, dict)
    ]
    return Usage(
        tier=str(raw.get("tier") or ""),
        allowed=bool(raw.get("allowed", False)),
        reason=raw.get("reason"),
        period_start=raw.get("period_start"),
        period_end=raw.get("period_end"),
        gb_used=float(raw.get("gb_used") or 0.0),
        gb_limit=_float_or_none(raw.get("gb_limit")),
        gb_remaining=_float_or_none(raw.get("gb_remaining")),
        gb_pct=_float_or_none(raw.get("gb_pct")),
        topup_gb_remaining=float(raw.get("topup_gb_remaining") or 0.0),
        by_kind_bytes={
            str(k): int(v) for k, v in (raw.get("by_kind_bytes") or {}).items()
        },
        periods=periods,
        raw=raw,
    )


def whoami_op() -> Op[WhoAmI]:
    return _Op("GET", WHOAMI_PATH, parse=_whoami, root=True)


def usage_op() -> Op[Usage]:
    return _Op("GET", "activity/usage", parse=_usage)
