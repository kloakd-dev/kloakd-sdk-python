"""
KLOAKD SDK — Client classes.

Provides two client classes:

    Kloakd      — synchronous (default, uses httpx.Client internally)
    AsyncKloakd — fully async (uses httpx.AsyncClient internally)

Both expose identical namespace APIs::

    client.evadr    — EvadrNamespace
    client.webgrph  — WebgrphNamespace
    client.skanyr   — SkanyrNamespace
    client.nexus    — NexusNamespace
    client.parlyr   — ParlyrNamespace
    client.fetchyr  — FetchyrNamespace
    client.kolektr  — KolektrNamespace
    client.browser  — BrowserNamespace (browser sessions, KloakdPage)
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Dict, Iterator, List, Optional, Sequence, Union

from kloakd._account import usage_op, whoami_op
from kloakd._artifacts import artifact_content_path, get_artifact_op
from kloakd._batch import (
    batch_control_op,
    batch_job_results_op,
    create_batch_job_op,
    get_batch_job_op,
    get_unified_scrape_op,
    list_batch_jobs_op,
    parse_unified_result,
    unified_scrape_body,
)
from kloakd._download import (
    AsyncExportDownload,
    ExportDownload,
    asave_export,
    check_export_format,
    save_export,
)
from kloakd._handoff import DEFAULT_POLL_INTERVAL, DEFAULT_POLL_TIMEOUT, PollOptions
from kloakd._http import _AsyncHttpTransport, _HttpTransport
from kloakd.errors import (
    AuthenticationError,
    BillingUnavailableError,
    NotEntitledError,
    PaymentRequiredError,
    QuotaExceededError,
    RateLimitError,
)
from kloakd.models import (
    Usage,
    WhoAmI,
    Artifact,
    BatchJob,
    BatchJobResults,
    BatchJobsPage,
    CrawlPage,
    CrawlProgressEvent,
    CrawlResult,
    FetchResult,
    SavedExport,
    SiteCrawlResult,
    UnifiedScrapeResult,
    UnifiedScrapeStatus,
)
from kloakd.modules._ops import arun, as_dict, run, seg
from kloakd.modules.evadr import AsyncEvadrNamespace, EvadrNamespace
from kloakd.modules.fetchyr import AsyncFetchyrNamespace, FetchyrNamespace
from kloakd._browser import AsyncBrowserNamespace, BrowserNamespace
from kloakd.modules.kolektr import AsyncKolektrNamespace, KolektrNamespace
from kloakd.modules.nexus import AsyncNexusNamespace, NexusNamespace
from kloakd.modules.parlyr import AsyncParlyrNamespace, ParlyrNamespace
from kloakd.modules.skanyr import AsyncSkanyrNamespace, SkanyrNamespace
from kloakd.modules.webgrph import AsyncWebgrphNamespace, WebgrphNamespace

_DEFAULT_BASE_URL = "https://api.kloakd.dev"
# Above the API's 85 s synchronous wait, so a long request receives its 202
# hand-off instead of timing out (kobe-scraper kernel/sync_handoff.py).
_DEFAULT_TIMEOUT = 100.0
_DEFAULT_MAX_RETRIES = 3

#: Errors that end a crawl() instead of failing one page: the next page
#: would fail the same way (billing, plan, key or rate limit).
_FATAL_ERRORS = (
    PaymentRequiredError,
    QuotaExceededError,
    BillingUnavailableError,
    NotEntitledError,
    AuthenticationError,
    RateLimitError,
)

ExtractSchema = Union[Dict[str, Any], List[Dict[str, Any]]]


def _page(fetch: FetchResult, structured_data: Optional[Dict[str, Any]]) -> CrawlPage:
    return CrawlPage(
        success=fetch.success,
        url=fetch.url,
        status_code=fetch.status_code,
        tier_used=fetch.tier_used,
        html=fetch.html,
        structured_data=structured_data,
        artifact_id=fetch.artifact_id,
        error=fetch.error,
    )


def _site_result(
    url: str, crawl: CrawlResult, pages: List[CrawlPage]
) -> SiteCrawlResult:
    """The crawl's own success and error, with the per-page counts."""
    fetched = sum(1 for p in pages if p.ok)
    return SiteCrawlResult(
        success=crawl.success,
        url=url,
        total_pages_discovered=crawl.total_pages,
        pages_fetched=fetched,
        pages_failed=len(pages) - fetched,
        pages=pages,
        crawl_artifact_id=crawl.artifact_id,
        error=crawl.error,
        crawl_id=crawl.crawl_id,
        crawl_status=crawl.status,
        held=crawl.held,
        message=crawl.message,
    )


class Kloakd:
    """
    KLOAKD API client — synchronous.

    The default client. All methods block until complete. For async/await
    usage, use AsyncKloakd instead.

    Args:
        api_key: Bearer API key (``sk-live-...`` or ``sk-test-...``).
            Generate at https://app.kloakd.dev/settings/api-keys.
        organization_id: Your organization UUID from the KLOAKD dashboard.
        base_url: API base URL. Defaults to ``https://api.kloakd.dev``.
        timeout: HTTP timeout in seconds. Defaults to 100.0, above the
            API's 85 s synchronous wait, so a long request gets its 202
            hand-off rather than a client timeout.
        max_retries: Max retry attempts on retryable errors. Defaults to 3.
        http_client: Optional pre-built httpx.Client (useful in tests).
        poll_interval: Seconds before the first poll of a request the API
            hands off as a job (HTTP 202); each later wait is half as long
            again, up to 15 s. Defaults to 3.0.
        poll_timeout: Seconds to follow a handed-off request before
            JobTimeoutError. Defaults to 900 (15 minutes).

    Example::

        from kloakd import Kloakd

        client = Kloakd(
            api_key="sk-live-abc123",
            organization_id="your-org-uuid",
        )

        fetch = client.evadr.fetch("https://books.toscrape.com")
        data  = client.kolektr.page(
            "https://books.toscrape.com",
            schema={"title": "css:h3 a", "price": "css:p.price_color"},
            fetch_artifact_id=fetch.artifact_id,
        )
        print(data.records[:3])
    """

    def __init__(
        self,
        api_key: str,
        organization_id: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        http_client: Optional[Any] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("Kloakd: api_key is required")
        if not organization_id or not organization_id.strip():
            raise ValueError("Kloakd: organization_id is required")

        self._transport = _HttpTransport(
            api_key=api_key,
            organization_id=organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
            poll=PollOptions(poll_interval, poll_timeout),
        )

        self.evadr = EvadrNamespace(self._transport)
        self.webgrph = WebgrphNamespace(self._transport)
        self.skanyr = SkanyrNamespace(self._transport)
        self.nexus = NexusNamespace(self._transport)
        self.parlyr = ParlyrNamespace(self._transport)
        self.fetchyr = FetchyrNamespace(self._transport)
        self.kolektr = KolektrNamespace(self._transport)
        self.browser = BrowserNamespace(self._transport)

    @classmethod
    def from_api_key(
        cls,
        api_key: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        http_client: Optional[Any] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> "Kloakd":
        """A client for the organisation ``api_key`` acts for, which it asks
        the API first (``GET /api/v1/auth/whoami``): no organisation id
        needed. Raises AuthenticationError (401) for an invalid key.

        Example::

            client = Kloakd.from_api_key(os.environ["KLOAKD_API_KEY"])
            print(client.organization_id)
        """
        if not api_key or not api_key.strip():
            raise ValueError("Kloakd: api_key is required")
        probe = _HttpTransport(
            api_key=api_key,
            organization_id="",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        me = run(probe, whoami_op())
        if not me.organization_id:
            raise ValueError("Kloakd: the API named no organisation for this key")
        return cls(
            api_key,
            me.organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
            poll_interval=poll_interval,
            poll_timeout=poll_timeout,
        )

    @property
    def organization_id(self) -> str:
        """The organisation this client acts for."""
        return str(self._transport._organization_id)

    def whoami(self) -> WhoAmI:
        """The organisation this API key acts for: its id, slug, name, plan
        (the billing tier every route applies) and modules
        (``GET /api/v1/auth/whoami``). Not metered."""
        return run(self._transport, whoami_op())

    def usage(self) -> Usage:
        """The organisation's data use this billing period: GB used, the
        plan's limit, what remains, top-ups, and the bytes by kind of work
        (``GET activity/usage``). Not metered."""
        return run(self._transport, usage_op())

    def crawl(
        self,
        url: str,
        max_depth: Optional[int] = None,
        max_pages: Optional[int] = None,
        extract_schema: Optional[ExtractSchema] = None,
        session_artifact_id: Optional[str] = None,
        include_external_links: bool = False,
        poll_timeout: float = 300.0,
        poll_interval: float = 2.0,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> SiteCrawlResult:
        """
        Crawl a site: discover, fetch, and optionally extract in one call.

        This is the high-level orchestrator that chains:
        1. ``webgrph.crawl()`` — BFS discovery (polls until crawl completes)
        2. ``evadr.fetch()`` — anti-bot fetch per page
        3. ``kolektr.page()`` — structured extraction (if ``extract_schema``)

        A page that fails is marked ``success=False`` and the crawl goes on;
        billing, plan, API-key and rate-limit errors (PaymentRequiredError,
        QuotaExceededError, BillingUnavailableError, NotEntitledError,
        AuthenticationError, RateLimitError) are raised, since every later
        page would fail the same way. The result's ``success`` and ``error``
        are the crawl's own (False, with the reason, when the crawl failed
        or was still running after ``poll_timeout``).

        A crawl held for quota is not an error and is not raised: the result
        has ``held`` True, ``success`` False, ``error`` None, ``message``
        the server's text and no pages. The crawl resumes by itself on the
        same id when the organization's quota returns (after 30 days held
        it ends failed with ``held_quota_expired``); wait for it later with
        ``client.webgrph.wait_for_crawl(result.crawl_id)``.

        Args:
            url: Root URL to crawl.
            max_depth: Maximum BFS depth. Sent only when given; left out,
                the API uses the plan's default.
            max_pages: Maximum pages to crawl. Sent only when given; left
                out, the API uses the plan's default.
            extract_schema: Per-page extraction schema, as for
                ``kolektr.page``: the ``{field: "css:selector"}`` shorthand,
                a list of fields, or a full schema_spec.
            session_artifact_id: AUTHENTICATED_SESSION artifact from Fetchyr.
            include_external_links: Follow off-domain links.
            poll_timeout: Max seconds to wait for crawl discovery. Default 300.
            poll_interval: Seconds between status polls. Default 2.
            robots_acknowledged_hosts: Hosts whose robots.txt stop you
                acknowledge (keyword-only), sent with the crawl and with each
                page's fetch and extraction: the ``host`` of a
                RobotsDisallowedError. Recorded by KLOAKD; these requests only.
                A page robots.txt stops otherwise is marked failed.

        Returns:
            SiteCrawlResult with pages, fetch stats, and optional extracted data.

        Example::

            result = client.crawl(
                "https://example.com",
                max_depth=2,
                extract_schema={"title": "css:h1", "content": "css:article"},
            )
            print(f"Crawled {result.total_pages_discovered} pages")
            for page in result.pages:
                print(f"  {page.url} — {page.status_code}")
        """
        crawl_result = self.webgrph.crawl(
            url,
            max_depth=max_depth,
            max_pages=max_pages,
            include_external_links=include_external_links,
            session_artifact_id=session_artifact_id,
            poll_timeout=poll_timeout,
            poll_interval=poll_interval,
            robots_acknowledged_hosts=robots_acknowledged_hosts,
        )

        pages: List[CrawlPage] = []
        for node in crawl_result.pages:
            pages.append(self._crawl_page(
                node.url, extract_schema, session_artifact_id, robots_acknowledged_hosts
            ))
        return _site_result(url, crawl_result, pages)

    def crawl_stream(
        self,
        url: str,
        max_depth: Optional[int] = None,
        max_pages: Optional[int] = None,
        extract_schema: Optional[ExtractSchema] = None,
        session_artifact_id: Optional[str] = None,
        include_external_links: bool = False,
        poll_timeout: float = 300.0,
        poll_interval: float = 2.0,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> Iterator[CrawlProgressEvent]:
        """
        Streaming crawl: yields CrawlProgressEvent as pages are processed.

        Same as ``crawl()`` but yields events in real-time instead of
        returning a single result. Event types:
        - ``discovery_started`` — crawl discovery started (emitted by the SDK)
        - ``discovery_complete`` — the crawl ended, or is held for quota
          (``success``/``error`` are the crawl's own; ``metadata`` has
          ``crawl_id``, ``status``, ``held`` and ``message``)
        - ``page_fetching`` — started fetching a page
        - ``page_fetched`` — page fetched successfully
        - ``page_failed`` — page fetch failed
        - ``crawl_complete`` — crawl finished, result in metadata

        Example::

            for event in client.crawl_stream("https://example.com", max_depth=2):
                if event.type == "page_fetched":
                    print(f"  [{event.page}/{event.total}] {event.url} OK")
                elif event.type == "crawl_complete":
                    print("Done!")
        """
        yield CrawlProgressEvent(type="discovery_started", url=url)

        crawl_result = self.webgrph.crawl(
            url,
            max_depth=max_depth,
            max_pages=max_pages,
            include_external_links=include_external_links,
            session_artifact_id=session_artifact_id,
            poll_timeout=poll_timeout,
            poll_interval=poll_interval,
            robots_acknowledged_hosts=robots_acknowledged_hosts,
        )

        total = crawl_result.total_pages
        yield CrawlProgressEvent(
            type="discovery_complete",
            url=url,
            total=total,
            success=crawl_result.success,
            error=crawl_result.error,
            metadata={
                "pages_found": total,
                "crawl_id": crawl_result.crawl_id,
                "status": crawl_result.status,
                "held": crawl_result.held,
                "message": crawl_result.message,
            },
        )

        pages: List[CrawlPage] = []
        for i, node in enumerate(crawl_result.pages):
            page_num = i + 1
            yield CrawlProgressEvent(
                type="page_fetching", url=node.url, page=page_num, total=total
            )
            page = self._crawl_page(
                node.url, extract_schema, session_artifact_id, robots_acknowledged_hosts
            )
            pages.append(page)
            if page.ok:
                yield CrawlProgressEvent(
                    type="page_fetched",
                    url=node.url,
                    page=page_num,
                    total=total,
                    success=True,
                    metadata={"tier_used": page.tier_used},
                )
            else:
                yield CrawlProgressEvent(
                    type="page_failed",
                    url=node.url,
                    page=page_num,
                    total=total,
                    success=False,
                    error=page.error,
                )

        result = _site_result(url, crawl_result, pages)
        yield CrawlProgressEvent(
            type="crawl_complete",
            url=url,
            total=total,
            success=result.success,
            error=result.error,
            metadata={"result": result},
        )

    def get_handoff(self, job_id: str) -> Dict[str, Any]:
        """The state of a request the API handed off as a job (HTTP 202):
        ``{"job_id", "status": "running" | "completed" | "failed",
        "result"?, "error"?}`` (``GET /api/v1/organizations/{org}/handoff/{job_id}``,
        kobe-scraper kernel/sync_handoff.py). A job unknown or expired (an
        hour after it ends) raises ApiError 404."""
        url = self._transport._handoff_url(job_id)
        return as_dict(self._transport._send("GET", url)[1])

    def wait_for_handoff(
        self,
        job_id: str,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> Dict[str, Any]:
        """Poll a handed-off request until it completes; returns the route's
        own response body. Use it to resume after JobTimeoutError
        (``e.job_id``). A failed or expired job raises JobFailedError."""
        return self._transport.follow(
            job_id,
            self._transport._handoff_url(job_id),
            PollOptions(poll_interval, timeout),
        )

    def export_batch_job(
        self, batch_job_id: str, format: str = "json"
    ) -> ExportDownload:
        """A batch job's results as a streamed file (``format``: json,
        ndjson or csv; ``GET batch-jobs/{id}/export``, kobe-scraper
        kernel/batch_export_router.py). Close the result, or use it as a
        context manager. An unknown job raises ApiError 404; a ``format``
        other than the three raises ValueError."""
        response, client = self._transport.open_stream(
            f"batch-jobs/{seg(batch_job_id)}/export",
            {"format": check_export_format(format)},
        )
        return ExportDownload(response, client)

    def download_batch_job(
        self, batch_job_id: str, path: str, format: str = "json"
    ) -> SavedExport:
        """Write a batch job's results to the file ``path`` as they arrive.
        The file is created once the API has answered 200."""
        return save_export(self.export_batch_job(batch_job_id, format), path)

    def create_batch_job(
        self,
        urls: List[str],
        extraction_config: Optional[Dict[str, Any]] = None,
        crawl_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        fields: Optional[List[str]] = None,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> BatchJob:
        """Create a batch job: one extraction per URL (``POST batch-jobs``,
        201). ``extraction_config`` says how each URL is extracted (for
        example ``{"selectors": {"title": "h1"}}``); ``crawl_id`` is the
        crawl the URLs came from (its detected-API records are added to the
        results); ``entity_type`` is what each page holds; ``fields`` are
        the names of the fields to extract. The batch holds one work slot
        until it ends.

        Raises ForbiddenError (403 ``test_key_not_allowed``) for a test
        key, ApiError 413 ``batch_too_large`` over the tier's URL limit,
        ApiError 422 for an empty list, ConcurrencyLimitError (409) at the
        tier's running batches, and ApiError 503 ``dispatch_failed`` when
        the batch could not be queued (nothing was started). Never
        retried.

        ``robots_acknowledged_hosts`` (keyword-only): hosts whose robots.txt
        stop you acknowledge for the batch's items (recorded by KLOAKD). An
        item robots.txt stops otherwise fails with ``ROBOTS_DISALLOWED`` in
        its error; the batch itself is not refused."""
        op = create_batch_job_op(
            urls,
            extraction_config,
            crawl_id,
            entity_type,
            fields,
            robots_acknowledged_hosts,
        )
        return run(self._transport, op)

    def get_batch_job(self, batch_job_id: str) -> BatchJob:
        """A batch job's state (``GET batch-jobs/{batch_job_id}``). A batch
        that is not yours raises ApiError 404."""
        return run(self._transport, get_batch_job_op(batch_job_id))

    def list_batch_jobs(
        self,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
        status: Optional[Sequence[str]] = None,
    ) -> BatchJobsPage:
        """The organisation's batch jobs, newest first (``GET batch-jobs``;
        ``page_size`` 1 to 100, the API's default is 20). ``status``: only
        batches in these states (``pending``, ``running``, ``paused``,
        ``completed``, ``failed``, ``cancelled``, ``held_quota``; any other
        value raises ApiError 422); ``total`` then counts the matching
        batches."""
        return run(self._transport, list_batch_jobs_op(page, page_size, status))

    def get_batch_job_results(
        self,
        batch_job_id: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> BatchJobResults:
        """A batch's items with what each extracted
        (``GET batch-jobs/{batch_job_id}/results``). Every item without
        ``limit``; with ``limit`` (1 to 1000) that many from ``offset``,
        and the counts are then of the whole batch. To download the rows
        use ``export_batch_job``."""
        return run(self._transport, batch_job_results_op(batch_job_id, limit, offset))

    def pause_batch_job(self, batch_job_id: str) -> BatchJob:
        """Pause a running batch (``POST batch-jobs/{batch_job_id}/pause``).
        Items already running finish; no other item starts until
        ``resume_batch_job``. Pausing a paused batch changes nothing. A
        batch in any other state raises ApiError 409 with ``code``
        ``invalid_batch_transition``."""
        return run(self._transport, batch_control_op(batch_job_id, "pause"))

    def resume_batch_job(self, batch_job_id: str) -> BatchJob:
        """Resume a paused batch (``POST batch-jobs/{batch_job_id}/resume``):
        the items held while it was paused are queued again, each once.
        Resuming a running batch changes nothing. A batch in any other
        state raises ApiError 409 with ``code``
        ``invalid_batch_transition``. Gated like creation (quota, payment,
        ConcurrencyLimitError at the tier's running batches). ApiError 503
        with ``code`` ``dispatch_failed`` means the items could not be
        queued and the batch is paused again: call it again."""
        return run(self._transport, batch_control_op(batch_job_id, "resume"))

    def cancel_batch_job(self, batch_job_id: str) -> BatchJob:
        """Cancel a batch and every item of it that has not ended
        (``POST batch-jobs/{batch_job_id}/cancel``). Completed and failed
        items keep their results. Cancelling a cancelled batch changes
        nothing. A batch that has completed or failed raises ApiError 409
        with ``code`` ``invalid_batch_transition``."""
        return run(self._transport, batch_control_op(batch_job_id, "cancel"))

    def unified_scrape(
        self,
        url: str,
        prompt: Optional[str] = None,
        mode: Optional[str] = None,
        schema: Optional[Dict[str, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        constraints: Optional[Dict[str, Any]] = None,
        session_artifact_id: Optional[str] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> UnifiedScrapeResult:
        """Scrape a URL and let the API choose how (``POST
        scraping/unified``): level 1 (direct extraction) or level 2 (the
        Strategy Engine), with escalation when the first fails.

        ``prompt`` says what to extract; ``mode`` is ``auto`` (the API's
        default), ``level1`` or ``level2``; ``schema`` maps a field name to
        its description (made from ``prompt`` when omitted); ``options``
        are scraping options; ``context`` and ``constraints`` are for the
        Strategy Engine; ``session_artifact_id`` is a login session's id.

        Needs a live API key entitled to Kolektr and Nexus (ForbiddenError,
        403 ``test_key_not_allowed`` or ``module_not_entitled``). A request
        the API hands off as a job (202) is followed to its result, as
        ``evadr.fetch`` is. The answer names the job; read its state and
        data with ``get_unified_scrape``. When the URL is behind a login
        the answer has ``auth_required`` true and nothing was scraped.

        Check ``status``: when the scrape fails the API still answers with
        ``success`` true and ``status`` ``"failed"``, without the error
        text, and that answer's ``job_id`` names no stored job, so
        ``get_unified_scrape`` on it raises ApiError 404.

        ``robots_acknowledged_hosts`` (keyword-only): hosts whose robots.txt
        stop you acknowledge for this request: the ``host`` of a
        RobotsDisallowedError (recorded by KLOAKD; this request only)."""
        raw = self._transport.post_following(
            "scraping/unified",
            unified_scrape_body(
                url,
                prompt,
                mode,
                schema,
                options,
                context,
                constraints,
                session_artifact_id,
                robots_acknowledged_hosts,
            ),
            PollOptions(poll_interval, poll_timeout),
        )
        return parse_unified_result(raw)

    def get_unified_scrape(self, job_id: str) -> UnifiedScrapeStatus:
        """The state of a unified scrape job and, once it has one, its
        result (``GET scraping/unified/{job_id}``). A job that is not yours
        raises ApiError 404."""
        return run(self._transport, get_unified_scrape_op(job_id))

    def get_artifact(self, artifact_id: str) -> Artifact:
        """A fetch's stored page: its metadata (``GET artifacts/{id}``). Only
        a fetched page of your organization (``type`` ``FETCHED_CONTENT`` or
        ``DEGRADED_FETCHED_CONTENT``; a fetch's ``artifact_id``).

        Raises:
            ApiError: 404 ("Artifact not found") for an unknown id, another
                organization's artifact, a session or cookie artifact, or
                one with no HTML; 422 for an id that is not a UUID.
            ForbiddenError: 403 for another organization.
        """
        return run(self._transport, get_artifact_op(artifact_id))

    def download_artifact(self, artifact_id: str) -> bytes:
        """The stored page itself, as bytes (``GET artifacts/{id}/content``):
        the HTML as fetched (``text/html; charset=utf-8``, sent as an
        attachment named ``<host>-<id8>.html``). Decode it with
        ``.decode("utf-8")``. Do not render it unsandboxed: it is the
        site's page, scripts included. Same errors as ``get_artifact``."""
        return self._transport.request_bytes(
            "GET", artifact_content_path(artifact_id)
        )

    def _crawl_page(
        self,
        url: str,
        extract_schema: Optional[ExtractSchema],
        session_artifact_id: Optional[str],
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> CrawlPage:
        """Fetch (and extract) one crawled page. A page error marks only that
        page failed; billing, plan, key and rate-limit errors are raised."""
        try:
            fetch = self.evadr.fetch(
                url,
                session_artifact_id=session_artifact_id,
                robots_acknowledged_hosts=robots_acknowledged_hosts,
            )
            structured_data: Optional[Dict[str, Any]] = None
            if extract_schema and fetch.success:
                extraction = self.kolektr.page(
                    url,
                    schema=extract_schema,
                    fetch_artifact_id=fetch.artifact_id,
                    session_artifact_id=session_artifact_id,
                    robots_acknowledged_hosts=robots_acknowledged_hosts,
                )
                if extraction.records:
                    structured_data = extraction.records[0]
            return _page(fetch, structured_data)
        except _FATAL_ERRORS:
            raise
        except Exception as exc:
            return CrawlPage(success=False, url=url, error=str(exc))

    def __repr__(self) -> str:
        return (
            f"Kloakd(organization_id={self._transport._organization_id!r}, "
            f"base_url={self._transport._base_url!r})"
        )


class AsyncKloakd:
    """
    KLOAKD API client — fully asynchronous.

    All namespace methods are coroutines (must be awaited). SSE stream
    methods are async context managers yielding async iterators.

    Args:
        api_key: Bearer API key.
        organization_id: Your organization UUID.
        base_url: API base URL. Defaults to ``https://api.kloakd.dev``.
        timeout: HTTP timeout in seconds. Defaults to 100.0, above the
            API's 85 s synchronous wait, so a long request gets its 202
            hand-off rather than a client timeout.
        max_retries: Max retry attempts on retryable errors. Defaults to 3.
        http_client: Optional pre-built httpx.AsyncClient (useful in tests).
        poll_interval, poll_timeout: As for Kloakd.

    Example::

        from kloakd import AsyncKloakd

        client = AsyncKloakd(
            api_key="sk-live-abc123",
            organization_id="your-org-uuid",
        )

        async def main():
            fetch = await client.evadr.fetch("https://books.toscrape.com")
            data  = await client.kolektr.page(
                "https://books.toscrape.com",
                fetch_artifact_id=fetch.artifact_id,
            )
            print(data.records[:3])

            # SSE stream
            async for event in client.webgrph.crawl_stream("https://books.toscrape.com"):
                print(event.type, event.url)
    """

    def __init__(
        self,
        api_key: str,
        organization_id: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        http_client: Optional[Any] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("AsyncKloakd: api_key is required")
        if not organization_id or not organization_id.strip():
            raise ValueError("AsyncKloakd: organization_id is required")

        self._transport = _AsyncHttpTransport(
            api_key=api_key,
            organization_id=organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
            poll=PollOptions(poll_interval, poll_timeout),
        )

        self.evadr = AsyncEvadrNamespace(self._transport)
        self.webgrph = AsyncWebgrphNamespace(self._transport)
        self.skanyr = AsyncSkanyrNamespace(self._transport)
        self.nexus = AsyncNexusNamespace(self._transport)
        self.parlyr = AsyncParlyrNamespace(self._transport)
        self.fetchyr = AsyncFetchyrNamespace(self._transport)
        self.kolektr = AsyncKolektrNamespace(self._transport)
        self.browser = AsyncBrowserNamespace(self._transport)

    @classmethod
    async def from_api_key(
        cls,
        api_key: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        http_client: Optional[Any] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> "AsyncKloakd":
        """A client for the organisation ``api_key`` acts for, which it asks
        the API first (``GET /api/v1/auth/whoami``): no organisation id
        needed. Raises AuthenticationError (401) for an invalid key.

        Example::

            client = await AsyncKloakd.from_api_key(os.environ["KLOAKD_API_KEY"])
            print(client.organization_id)
        """
        if not api_key or not api_key.strip():
            raise ValueError("AsyncKloakd: api_key is required")
        probe = _AsyncHttpTransport(
            api_key=api_key,
            organization_id="",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        me = await arun(probe, whoami_op())
        if not me.organization_id:
            raise ValueError("AsyncKloakd: the API named no organisation for this key")
        return cls(
            api_key,
            me.organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
            poll_interval=poll_interval,
            poll_timeout=poll_timeout,
        )

    @property
    def organization_id(self) -> str:
        """The organisation this client acts for."""
        return str(self._transport._organization_id)

    async def whoami(self) -> WhoAmI:
        """The organisation this API key acts for: its id, slug, name, plan
        (the billing tier every route applies) and modules
        (``GET /api/v1/auth/whoami``). Not metered."""
        return await arun(self._transport, whoami_op())

    async def usage(self) -> Usage:
        """The organisation's data use this billing period: GB used, the
        plan's limit, what remains, top-ups, and the bytes by kind of work
        (``GET activity/usage``). Not metered."""
        return await arun(self._transport, usage_op())

    async def crawl(
        self,
        url: str,
        max_depth: Optional[int] = None,
        max_pages: Optional[int] = None,
        extract_schema: Optional[ExtractSchema] = None,
        session_artifact_id: Optional[str] = None,
        include_external_links: bool = False,
        poll_timeout: float = 300.0,
        poll_interval: float = 2.0,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> SiteCrawlResult:
        """
        Async crawl: discover, fetch, and optionally extract in one call.

        Async equivalent of ``Kloakd.crawl()``. See that method for full docs.

        Example::

            result = await client.crawl(
                "https://example.com",
                max_depth=2,
                extract_schema={"title": "css:h1"},
            )
        """
        crawl_result = await self.webgrph.crawl(
            url,
            max_depth=max_depth,
            max_pages=max_pages,
            include_external_links=include_external_links,
            session_artifact_id=session_artifact_id,
            poll_timeout=poll_timeout,
            poll_interval=poll_interval,
            robots_acknowledged_hosts=robots_acknowledged_hosts,
        )

        pages: List[CrawlPage] = []
        for node in crawl_result.pages:
            pages.append(await self._crawl_page(
                node.url, extract_schema, session_artifact_id, robots_acknowledged_hosts
            ))
        return _site_result(url, crawl_result, pages)

    async def crawl_stream(
        self,
        url: str,
        max_depth: Optional[int] = None,
        max_pages: Optional[int] = None,
        extract_schema: Optional[ExtractSchema] = None,
        session_artifact_id: Optional[str] = None,
        include_external_links: bool = False,
        poll_timeout: float = 300.0,
        poll_interval: float = 2.0,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> "AsyncIterator[CrawlProgressEvent]":
        """
        Async streaming crawl: yields CrawlProgressEvent as pages are processed.

        Async equivalent of ``Kloakd.crawl_stream()``. See that method for full docs.

        Example::

            async for event in client.crawl_stream("https://example.com", max_depth=2):
                if event.type == "page_fetched":
                    print(f"  [{event.page}/{event.total}] {event.url} OK")
        """
        yield CrawlProgressEvent(type="discovery_started", url=url)

        crawl_result = await self.webgrph.crawl(
            url,
            max_depth=max_depth,
            max_pages=max_pages,
            include_external_links=include_external_links,
            session_artifact_id=session_artifact_id,
            poll_timeout=poll_timeout,
            poll_interval=poll_interval,
            robots_acknowledged_hosts=robots_acknowledged_hosts,
        )

        total = crawl_result.total_pages
        yield CrawlProgressEvent(
            type="discovery_complete",
            url=url,
            total=total,
            success=crawl_result.success,
            error=crawl_result.error,
            metadata={
                "pages_found": total,
                "crawl_id": crawl_result.crawl_id,
                "status": crawl_result.status,
                "held": crawl_result.held,
                "message": crawl_result.message,
            },
        )

        pages: List[CrawlPage] = []
        for i, node in enumerate(crawl_result.pages):
            page_num = i + 1
            yield CrawlProgressEvent(
                type="page_fetching", url=node.url, page=page_num, total=total
            )
            page = await self._crawl_page(
                node.url, extract_schema, session_artifact_id, robots_acknowledged_hosts
            )
            pages.append(page)
            if page.ok:
                yield CrawlProgressEvent(
                    type="page_fetched",
                    url=node.url,
                    page=page_num,
                    total=total,
                    success=True,
                    metadata={"tier_used": page.tier_used},
                )
            else:
                yield CrawlProgressEvent(
                    type="page_failed",
                    url=node.url,
                    page=page_num,
                    total=total,
                    success=False,
                    error=page.error,
                )

        result = _site_result(url, crawl_result, pages)
        yield CrawlProgressEvent(
            type="crawl_complete",
            url=url,
            total=total,
            success=result.success,
            error=result.error,
            metadata={"result": result},
        )

    async def get_handoff(self, job_id: str) -> Dict[str, Any]:
        """Async equivalent of Kloakd.get_handoff: the state of a request the API handed off as a job (HTTP 202):
        ``{"job_id", "status": "running" | "completed" | "failed",
        "result"?, "error"?}`` (``GET /api/v1/organizations/{org}/handoff/{job_id}``,
        kobe-scraper kernel/sync_handoff.py). A job unknown or expired (an
        hour after it ends) raises ApiError 404."""
        url = self._transport._handoff_url(job_id)
        return as_dict((await self._transport._send("GET", url))[1])

    async def wait_for_handoff(
        self,
        job_id: str,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        timeout: float = DEFAULT_POLL_TIMEOUT,
    ) -> Dict[str, Any]:
        """Async equivalent of Kloakd.wait_for_handoff: poll a handed-off request until it completes; returns the route's
        own response body. Use it to resume after JobTimeoutError
        (``e.job_id``). A failed or expired job raises JobFailedError."""
        return await self._transport.follow(
            job_id,
            self._transport._handoff_url(job_id),
            PollOptions(poll_interval, timeout),
        )

    async def export_batch_job(
        self, batch_job_id: str, format: str = "json"
    ) -> AsyncExportDownload:
        """Async equivalent of Kloakd.export_batch_job; close the result
        with ``aclose`` or use it with ``async with``."""
        response, client = await self._transport.open_stream(
            f"batch-jobs/{seg(batch_job_id)}/export",
            {"format": check_export_format(format)},
        )
        return AsyncExportDownload(response, client)

    async def download_batch_job(
        self, batch_job_id: str, path: str, format: str = "json"
    ) -> SavedExport:
        """Async equivalent of Kloakd.download_batch_job."""
        return await asave_export(
            await self.export_batch_job(batch_job_id, format), path
        )

    async def create_batch_job(
        self,
        urls: List[str],
        extraction_config: Optional[Dict[str, Any]] = None,
        crawl_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        fields: Optional[List[str]] = None,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> BatchJob:
        """Async equivalent of Kloakd.create_batch_job."""
        op = create_batch_job_op(
            urls,
            extraction_config,
            crawl_id,
            entity_type,
            fields,
            robots_acknowledged_hosts,
        )
        return await arun(self._transport, op)

    async def get_batch_job(self, batch_job_id: str) -> BatchJob:
        """Async equivalent of Kloakd.get_batch_job."""
        return await arun(self._transport, get_batch_job_op(batch_job_id))

    async def list_batch_jobs(
        self,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
        status: Optional[Sequence[str]] = None,
    ) -> BatchJobsPage:
        """Async equivalent of Kloakd.list_batch_jobs."""
        return await arun(
            self._transport, list_batch_jobs_op(page, page_size, status)
        )

    async def get_batch_job_results(
        self,
        batch_job_id: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> BatchJobResults:
        """Async equivalent of Kloakd.get_batch_job_results."""
        return await arun(self._transport, batch_job_results_op(batch_job_id, limit, offset))

    async def pause_batch_job(self, batch_job_id: str) -> BatchJob:
        """Async equivalent of Kloakd.pause_batch_job."""
        return await arun(self._transport, batch_control_op(batch_job_id, "pause"))

    async def resume_batch_job(self, batch_job_id: str) -> BatchJob:
        """Async equivalent of Kloakd.resume_batch_job."""
        return await arun(self._transport, batch_control_op(batch_job_id, "resume"))

    async def cancel_batch_job(self, batch_job_id: str) -> BatchJob:
        """Async equivalent of Kloakd.cancel_batch_job."""
        return await arun(self._transport, batch_control_op(batch_job_id, "cancel"))

    async def unified_scrape(
        self,
        url: str,
        prompt: Optional[str] = None,
        mode: Optional[str] = None,
        schema: Optional[Dict[str, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        constraints: Optional[Dict[str, Any]] = None,
        session_artifact_id: Optional[str] = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_POLL_TIMEOUT,
        *,
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> UnifiedScrapeResult:
        """Async equivalent of Kloakd.unified_scrape."""
        raw = await self._transport.post_following(
            "scraping/unified",
            unified_scrape_body(
                url,
                prompt,
                mode,
                schema,
                options,
                context,
                constraints,
                session_artifact_id,
                robots_acknowledged_hosts,
            ),
            PollOptions(poll_interval, poll_timeout),
        )
        return parse_unified_result(raw)

    async def get_unified_scrape(self, job_id: str) -> UnifiedScrapeStatus:
        """Async equivalent of Kloakd.get_unified_scrape."""
        return await arun(self._transport, get_unified_scrape_op(job_id))

    async def get_artifact(self, artifact_id: str) -> Artifact:
        """Async equivalent of Kloakd.get_artifact."""
        return await arun(self._transport, get_artifact_op(artifact_id))

    async def download_artifact(self, artifact_id: str) -> bytes:
        """Async equivalent of Kloakd.download_artifact."""
        return await self._transport.request_bytes(
            "GET", artifact_content_path(artifact_id)
        )

    async def _crawl_page(
        self,
        url: str,
        extract_schema: Optional[ExtractSchema],
        session_artifact_id: Optional[str],
        robots_acknowledged_hosts: Optional[Sequence[str]] = None,
    ) -> CrawlPage:
        """Fetch (and extract) one crawled page. A page error marks only that
        page failed; billing, plan, key and rate-limit errors are raised."""
        try:
            fetch = await self.evadr.fetch(
                url,
                session_artifact_id=session_artifact_id,
                robots_acknowledged_hosts=robots_acknowledged_hosts,
            )
            structured_data: Optional[Dict[str, Any]] = None
            if extract_schema and fetch.success:
                extraction = await self.kolektr.page(
                    url,
                    schema=extract_schema,
                    fetch_artifact_id=fetch.artifact_id,
                    session_artifact_id=session_artifact_id,
                    robots_acknowledged_hosts=robots_acknowledged_hosts,
                )
                if extraction.records:
                    structured_data = extraction.records[0]
            return _page(fetch, structured_data)
        except _FATAL_ERRORS:
            raise
        except Exception as exc:
            return CrawlPage(success=False, url=url, error=str(exc))

    def __repr__(self) -> str:
        return (
            f"AsyncKloakd(organization_id={self._transport._organization_id!r}, "
            f"base_url={self._transport._base_url!r})"
        )
