"""
KLOAKD Python SDK — Official client library for the KLOAKD API.

Quickstart::

    from kloakd import Kloakd

    client = Kloakd(
        api_key="sk-live-...",
        organization_id="your-org-id",
    )

    # Fetch with anti-bot bypass
    fetch = client.evadr.fetch("https://books.toscrape.com")

    # Extract — reuse the fetch artifact, no double-fetch
    data = client.kolektr.page(
        "https://books.toscrape.com",
        schema={"title": "css:h3 a", "price": "css:p.price_color"},
        item_selector="article.product_pod",  # one record per book
        fetch_artifact_id=fetch.artifact_id,
    )
    for record in data.records[:3]:
        print(record)

Requests that run long (fetch, extract, the Fetchyr form and login calls,
Nexus analyze/synthesize, the unified scrape) may be handed off by the API as a job
(HTTP 202, after about 85 s); the SDK follows it and returns the same result.
A request whose wait ran out raises JobTimeoutError; resume it with
``client.wait_for_handoff(e.job_id)``.

Documentation: https://docs.kloakd.dev/sdk/python
"""

from kloakd._client import AsyncKloakd, Kloakd
from kloakd._download import AsyncExportDownload, ExportDownload
from kloakd.errors import (
    ApiError,
    AuthenticationError,
    BillingUnavailableError,
    ConcurrencyLimitError,
    CostAcknowledgementRequiredError,
    CrawlerTaskNotRunError,
    ForbiddenError,
    JobFailedError,
    JobTimeoutError,
    KloakdError,
    NotEntitledError,
    PaymentRequiredError,
    PollUrlRefusedError,
    QuotaExceededError,
    RateLimitError,
    RobotsCheckUnavailableError,
    RobotsDisallowedError,
    RobotsExitsRefusedError,
    UpstreamError,
)
from kloakd.models import (
    AnalyzeResult,
    Artifact,
    Usage,
    UsagePeriod,
    WhoAmI,
    BatchJob,
    BatchJobItem,
    BatchJobResults,
    BatchJobsPage,
    ChatEvent,
    ChatTurn,
    CrawlContinueResult,
    CrawlEstimate,
    CrawlEstimateData,
    CrawlEstimateDataRange,
    CrawlEstimatePages,
    CrawlEstimatePlanLimits,
    CrawlEstimateRange,
    CrawlEstimateSite,
    CrawlEvent,
    CrawlExtractCancelResult,
    CrawlExtractContinueResult,
    CrawlExtractCrawl,
    CrawlExtractJob,
    CrawlExtractPage,
    CrawlExtractPagesResult,
    CrawlExtractResultsPage,
    CrawlExtractRow,
    CrawlExtractStatus,
    CrawlPage,
    CrawlProgressEvent,
    CrawlResult,
    DuplicateCheckResult,
    ExportCrawl,
    ExtractionResult,
    FetchEvent,
    FetchResult,
    FormDetectionResult,
    LoginSession,
    MfaChallenge,
    MfaDetectionResult,
    NexusAnalyzeResult,
    NexusSafetyCheck,
    NexusSynthesisResult,
    NexusVerifyResult,
    PageNode,
    ParseResult,
    SavedExport,
    SchemaField,
    SchemaSpec,
    SessionResult,
    SessionStatus,
    SiteCrawlResult,
    SiteMap,
    SiteMapBranch,
    UnifiedEscalation,
    UnifiedScrapeProgress,
    UnifiedScrapeResult,
    UnifiedScrapeStatus,
    WorkflowExecutionResult,
    WorkflowResult,
)
from kloakd._browser import (
    ApprovalRequiredError,
    AsyncKloakdPage,
    BrowserStepError,
    KloakdPage,
    SignInRequiredError,
)
from kloakd.modules.kolektr import schema_spec
from kloakd.modules.webgrph import PARTIAL_DATA_LIMIT, RESOURCE_EXTRAS

__version__ = "0.9.0"
__all__ = [
    # Clients
    "Kloakd",
    "AsyncKloakd",
    # Browser sessions
    "KloakdPage",
    "AsyncKloakdPage",
    "BrowserStepError",
    "ApprovalRequiredError",
    "SignInRequiredError",
    # Errors
    "KloakdError",
    "AuthenticationError",
    "NotEntitledError",
    "ForbiddenError",
    "ConcurrencyLimitError",
    "CostAcknowledgementRequiredError",
    "CrawlerTaskNotRunError",
    "RateLimitError",
    "UpstreamError",
    "ApiError",
    "PaymentRequiredError",
    "QuotaExceededError",
    "BillingUnavailableError",
    "RobotsDisallowedError",
    "RobotsCheckUnavailableError",
    "RobotsExitsRefusedError",
    "JobFailedError",
    "JobTimeoutError",
    "PollUrlRefusedError",
    # Evadr models
    "FetchResult",
    "FetchEvent",
    "AnalyzeResult",
    # Webgrph models
    "CrawlResult",
    "CrawlContinueResult",
    "CrawlEstimate",
    "CrawlEstimatePlanLimits",
    "CrawlEstimateSite",
    "CrawlEstimatePages",
    "CrawlEstimateRange",
    "CrawlEstimateData",
    "CrawlEstimateDataRange",
    "SiteMap",
    "SiteMapBranch",
    "Artifact",
    "Usage",
    "UsagePeriod",
    "WhoAmI",
    "CrawlEvent",
    "PageNode",
    "CrawlExtractJob",
    "CrawlExtractStatus",
    "CrawlExtractCrawl",
    "CrawlExtractRow",
    "CrawlExtractResultsPage",
    "CrawlExtractPage",
    "CrawlExtractPagesResult",
    "CrawlExtractCancelResult",
    "CrawlExtractContinueResult",
    # Exports (crawl-extract and batch jobs)
    "ExportDownload",
    "AsyncExportDownload",
    "SavedExport",
    "ExportCrawl",
    # Batch jobs
    "BatchJob",
    "BatchJobsPage",
    "BatchJobItem",
    "BatchJobResults",
    # Unified scrape
    "UnifiedScrapeResult",
    "UnifiedScrapeStatus",
    "UnifiedScrapeProgress",
    "UnifiedEscalation",
    # Crawl orchestrator models
    "CrawlPage",
    "SiteCrawlResult",
    "CrawlProgressEvent",
    # Nexus models
    "NexusAnalyzeResult",
    "NexusSynthesisResult",
    "NexusVerifyResult",
    "NexusSafetyCheck",
    # Parlyr models
    "ParseResult",
    "ChatEvent",
    "ChatTurn",
    # Fetchyr models
    "SessionResult",
    "LoginSession",
    "SessionStatus",
    "WorkflowResult",
    "WorkflowExecutionResult",
    "FormDetectionResult",
    "MfaDetectionResult",
    "MfaChallenge",
    "DuplicateCheckResult",
    # Kolektr models
    "ExtractionResult",
    "SchemaField",
    "SchemaSpec",
    "schema_spec",
    "RESOURCE_EXTRAS",
    "PARTIAL_DATA_LIMIT",
]
