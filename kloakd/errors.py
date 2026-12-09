"""
KLOAKD SDK — Error hierarchy.

All SDK errors descend from KloakdError. Catch the base class for broad
handling, or catch specific subclasses for targeted recovery.

Example::

    from kloakd.errors import KloakdError, RateLimitError, AuthenticationError

    try:
        result = client.evadr.fetch("https://example.com")
    except RateLimitError as e:
        time.sleep(e.retry_after)
    except AuthenticationError:
        # rotate API key
        raise
    except KloakdError as e:
        logger.error("KLOAKD API error %d: %s", e.status_code, e.message)
"""

from __future__ import annotations

from typing import Optional


class KloakdError(Exception):
    """
    Base class for all KLOAKD SDK errors.

    Attributes:
        message: Human-readable error description.
        status_code: HTTP status code from the API, or None for client-side errors.
        code: The API's error code (``detail.error``, e.g. ``rate_limited``,
            ``not_entitled``), or None when it sent none.
    """

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        code: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(status_code={self.status_code!r}, message={self.message!r})"


class AuthenticationError(KloakdError):
    """
    Raised when the API key is invalid or expired (HTTP 401).

    Resolution: generate a new API key from the KLOAKD dashboard
    at https://app.kloakd.dev/settings/api-keys.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=401)


class ForbiddenError(KloakdError):
    """
    Raised for HTTP 403. This class itself is a 403 that is not a plan
    restriction: the key or user may not access this resource (for example
    another organisation's). Plan restrictions raise its subclass
    NotEntitledError.
    """

    def __init__(self, message: str, code: Optional[str] = None) -> None:
        super().__init__(message, status_code=403, code=code)


class NotEntitledError(ForbiddenError):
    """
    Raised when the plan does not include the requested module or feature
    (HTTP 403 ``not_entitled`` or ``tier_access_denied``).

    Attributes:
        module: The module that requires a higher plan (e.g. "fetchyr"); for
            ``tier_access_denied`` the feature the tier lacks.
        upgrade_url: Direct URL to upgrade your plan.
        code: ``not_entitled`` or ``tier_access_denied``.
        feature: The feature the tier lacks (``tier_access_denied`` only).
        current_tier: The organisation's tier (``tier_access_denied`` only).
        required_tier: The tier the feature needs (``tier_access_denied`` only).
    """

    def __init__(
        self,
        message: str,
        module: str = "unknown",
        upgrade_url: str = "",
        code: str = "not_entitled",
        feature: Optional[str] = None,
        current_tier: Optional[str] = None,
        required_tier: Optional[str] = None,
    ) -> None:
        super().__init__(message, code=code)
        self.module = module
        self.upgrade_url = upgrade_url
        self.feature = feature
        self.current_tier = current_tier
        self.required_tier = required_tier

    def __repr__(self) -> str:
        return (
            f"NotEntitledError(module={self.module!r}, "
            f"upgrade_url={self.upgrade_url!r}, message={self.message!r})"
        )


class RateLimitError(KloakdError):
    """
    Raised when the request rate limit is exceeded (HTTP 429 ``rate_limited``).

    Attributes:
        retry_after: Seconds to wait before retrying. The SDK's built-in
            retry logic honours this (or ``reset_at``) automatically.
        reset_at: ISO 8601 timestamp when the rate limit window resets.
        quota_exhausted: True for the playground (test-key) quota, which
            does not reset: the API sends ``retry_after`` 0 and no
            ``reset_at`` (kobe-scraper kernel/gateway/rate_limiter.py), and
            the SDK does not retry.
        quota_used, quota_limit: The playground quota's use and size.
        upgrade_url: Where to upgrade (playground quota only).
    """

    def __init__(
        self,
        message: str,
        retry_after: int = 0,
        reset_at: str = "",
        quota_used: Optional[int] = None,
        quota_limit: Optional[int] = None,
        upgrade_url: Optional[str] = None,
    ) -> None:
        super().__init__(message, status_code=429, code="rate_limited")
        self.retry_after = retry_after
        self.reset_at = reset_at
        self.quota_used = quota_used
        self.quota_limit = quota_limit
        self.upgrade_url = upgrade_url

    @property
    def quota_exhausted(self) -> bool:
        """True for the playground quota: no wait will lift it (not retried)."""
        return self.retry_after <= 0 and not self.reset_at

    def __repr__(self) -> str:
        return (
            f"RateLimitError(retry_after={self.retry_after!r}, "
            f"reset_at={self.reset_at!r}, message={self.message!r})"
        )


class ConcurrencyLimitError(KloakdError):
    """
    Raised when every one of the organisation's work slots is in use
    (HTTP 409 ``concurrent_limit``). Not retried by the SDK: retry once a
    running call, crawl or batch finishes.

    Every metered call (a fetch, an extraction, a crawl start, ...) holds one
    slot while it runs; crawls and batches hold theirs until they end. The
    slots per plan (kobe-scraper kernel/gateway/dependencies.py
    ``_TIER_CONCURRENT_LIMITS``): Free 2, Starter 5, Pro 10, Pro+ 20,
    Developer 50, Enterprise 100.

    Attributes:
        concurrent_limit: The number of slots the plan has.
        active_crawls: Crawls and batches running or queued (tier limit
            only). For the batch limit (``create_batch_job``,
            ``resume_batch_job``) it is the API's ``active_batches``: the
            batches pending or running.
        active_requests: Other calls in flight (tier limit only; new in 0.6.0).
        tier: The organisation's tier (tier limit only).
    """

    def __init__(
        self,
        message: str,
        concurrent_limit: Optional[int] = None,
        active_crawls: Optional[int] = None,
        tier: Optional[str] = None,
        active_requests: Optional[int] = None,
    ) -> None:
        super().__init__(message, status_code=409)
        self.concurrent_limit = concurrent_limit
        self.active_crawls = active_crawls
        self.tier = tier
        self.active_requests = active_requests

    def __repr__(self) -> str:
        return (
            f"ConcurrencyLimitError(tier={self.tier!r}, "
            f"concurrent_limit={self.concurrent_limit!r}, "
            f"active_crawls={self.active_crawls!r}, "
            f"active_requests={self.active_requests!r}, message={self.message!r})"
        )


class UpstreamError(KloakdError):
    """
    Raised when the upstream site fetch fails (HTTP 502).

    This indicates the target website, not the KLOAKD API, is unreachable
    or returned an unexpected response. Retry with a different tier or proxy.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=502)


class ApiError(KloakdError):
    """
    Raised for any other 4xx or 5xx response not covered by a specific subclass.

    Attributes:
        status_code: The HTTP status code returned.
        message: Error detail from the API response body.
    """

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message, status_code=status_code)


class CostAcknowledgementRequiredError(ApiError):
    """
    Raised for HTTP 409 ``cost_acknowledgement_required``: the crawl's or
    crawl-extract's estimate needs consent (``consent_required``) and the
    request did not carry a valid ``estimate_id`` with
    ``cost_acknowledged=True``. Not retried.

    The API refuses this to a dashboard session only; an API key is not
    refused (the cost-control contract of 15 November 2026, section 4).
    Estimate again and pass ``estimate_id=est.estimate_id`` and
    ``cost_acknowledged=True`` to accept the estimate.

    A subclass of ApiError (``status_code`` 409, ``code``
    ``cost_acknowledgement_required``), so ``except ApiError`` still
    catches it.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)
        self.code = "cost_acknowledgement_required"


class CrawlerTaskNotRunError(ApiError):
    """
    Raised for HTTP 503 ``crawler_task_not_run``: ``fetchyr.authenticate``,
    ``detect_forms`` or ``fill_form`` did not run to its end on a crawler.
    ``message`` is the API's ``detail.message``. Not retried (a ``POST``).

    A subclass of ApiError (``status_code`` 503), so ``except ApiError``
    still catches it.

    Attributes:
        reason: The API's ``detail.reason``: ``no_crawler_free`` (try again
            shortly), ``episode_overran`` (it ran past its time limit),
            ``episode_task_failed`` (it failed on the crawler) or
            ``not_run``.
    """

    def __init__(self, message: str, reason: str = "") -> None:
        super().__init__(message, status_code=503)
        self.code = "crawler_task_not_run"
        self.reason = reason


class PaymentRequiredError(KloakdError):
    """
    Raised when a paid plan's last payment failed (HTTP 402
    ``payment_required``). New work starts again once the payment is settled.
    """

    def __init__(self, message: str, upgrade_url: str = "https://app.kloakd.dev/settings/billing") -> None:
        super().__init__(message, status_code=402)
        self.upgrade_url = upgrade_url


class QuotaExceededError(KloakdError):
    """
    Raised when the plan's GB allocation and this period's top-ups are used
    up (HTTP 429 ``gb_exhausted``). Not retried: retrying cannot succeed.
    """

    def __init__(self, message: str, tier: str = "", upgrade_url: str = "https://app.kloakd.dev/settings/billing") -> None:
        super().__init__(message, status_code=429)
        self.tier = tier
        self.upgrade_url = upgrade_url


class BillingUnavailableError(KloakdError):
    """
    Raised when the API could not check usage, so nothing was started
    (HTTP 503 ``billing_unavailable``). Retried after ``retry_after`` seconds.
    """

    def __init__(self, message: str, retry_after: float = 30.0) -> None:
        super().__init__(message, status_code=503)
        self.retry_after = retry_after


class RobotsDisallowedError(KloakdError):
    """
    Raised when the site's robots.txt stopped the request (HTTP 409
    ``ROBOTS_DISALLOWED``). Nothing was requested from the page. Not retried.

    KLOAKD reads a site's robots.txt before it asks for a page and stops when
    the file disallows the page (``reason`` ``disallowed``) or cannot be read
    (``unreadable``: a 5xx, a timeout or a dropped connection from the site).
    To go past the stop, call the same method again with the stopped host
    named: ``robots_acknowledged_hosts=[e.host]``. By naming a host you
    confirm you have the right to access its content despite its robots.txt
    and accept responsibility for doing so under the Terms
    (``terms_version``); KLOAKD records each acknowledgement. It counts for
    that request and those hosts only: nothing is remembered. The SDK never
    acknowledges on your behalf.

    Attributes:
        reason: ``disallowed`` or ``unreadable``.
        host: The host to name in ``robots_acknowledged_hosts`` (lower case,
            with its port when it is not the scheme's own).
        rule: The robots.txt rule that stopped it (e.g. ``Disallow: /``), or
            None (``unreadable``).
        url: The page that was stopped.
        redirected_from: The page asked for, when the stop is where it
            redirected to; None otherwise.
        terms_version: The Terms an acknowledgement is recorded under.
        acknowledge_field: The request field that acknowledges the stop
            (``robots_acknowledged_hosts``).
    """

    def __init__(
        self,
        message: str,
        reason: str = "",
        host: str = "",
        rule: Optional[str] = None,
        url: Optional[str] = None,
        redirected_from: Optional[str] = None,
        terms_version: Optional[str] = None,
        acknowledge_field: str = "robots_acknowledged_hosts",
    ) -> None:
        super().__init__(message, status_code=409, code="ROBOTS_DISALLOWED")
        self.reason = reason
        self.host = host
        self.rule = rule
        self.url = url
        self.redirected_from = redirected_from
        self.terms_version = terms_version
        self.acknowledge_field = acknowledge_field

    def __repr__(self) -> str:
        return (
            f"RobotsDisallowedError(reason={self.reason!r}, host={self.host!r}, "
            f"rule={self.rule!r}, message={self.message!r})"
        )


class RobotsCheckUnavailableError(KloakdError):
    """
    Raised when KLOAKD could not read the site's robots.txt for a reason of
    its own (HTTP 503 ``ROBOTS_CHECK_UNAVAILABLE``). Nothing was fetched and
    there is nothing to acknowledge. Retried after ``retry_after`` seconds,
    as ``billing_unavailable`` is; the subclass RobotsExitsRefusedError is not.

    Attributes:
        reason: Why, when the API says (``exits_refused``); None otherwise.
        host: The site's host.
        retry_after: Seconds to wait (the Retry-After header, else the body's
            ``retry_after_s``, else 30).
    """

    def __init__(
        self,
        message: str,
        reason: Optional[str] = None,
        host: str = "",
        retry_after: float = 30.0,
    ) -> None:
        super().__init__(message, status_code=503, code="ROBOTS_CHECK_UNAVAILABLE")
        self.reason = reason
        self.host = host
        self.retry_after = retry_after

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(reason={self.reason!r}, host={self.host!r}, "
            f"retry_after={self.retry_after!r}, message={self.message!r})"
        )


class RobotsExitsRefusedError(RobotsCheckUnavailableError):
    """
    Raised when every one of KLOAKD's exits refused to open a connection to
    the site, so its robots.txt could not be read (HTTP 503
    ``ROBOTS_CHECK_UNAVAILABLE`` with ``reason`` ``exits_refused``). This is
    not the site's answer and there is nothing to acknowledge. Not retried by
    the SDK: the exits refuse the site, not the moment.
    """


class JobFailedError(KloakdError):
    """Raised when a job (a handed-off fetch, an async fetch or a crawl) ended as failed."""

    def __init__(self, message: str, job_id: str) -> None:
        super().__init__(message, status_code=None)
        self.job_id = job_id


class JobTimeoutError(KloakdError):
    """Raised when a job was still running when the SDK's wait ran out.

    Resume with ``client.wait_for_handoff(e.job_id)`` (a handed-off request),
    ``client.evadr.wait_for_job(e.job_id)`` (a fetch job) or
    ``client.webgrph.get_crawl_status(e.job_id)`` (a crawl)."""

    def __init__(self, message: str, job_id: str) -> None:
        super().__init__(message, status_code=None)
        self.job_id = job_id


class PollUrlRefusedError(KloakdError):
    """Raised when a 202's ``poll_url`` is a full URL not on the configured
    base URL. The poll carries the API key, so it is not followed and
    nothing is sent there (GAP-SEC-37). A path (what the API sends) is
    always followed on the base URL. ``code`` is ``poll_url_refused``.

    Attributes:
        poll_url: The ``poll_url`` the API answered with.
        allowed_base_url: The configured base URL, the only one polled.
    """

    def __init__(self, poll_url: str, allowed_base_url: str) -> None:
        super().__init__(
            f"Refusing to poll {poll_url}: not on {allowed_base_url}",
            status_code=None,
            code="poll_url_refused",
        )
        self.poll_url = poll_url
        self.allowed_base_url = allowed_base_url
