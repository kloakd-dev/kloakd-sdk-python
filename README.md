# kloakd-sdk — Official Python SDK for KLOAKD

[![PyPI](https://img.shields.io/pypi/v/kloakd-sdk)](https://pypi.org/project/kloakd-sdk/)
[![Python](https://img.shields.io/pypi/pyversions/kloakd-sdk)](https://pypi.org/project/kloakd-sdk/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

The KLOAKD SDK gives Python developers typed access to the KLOAKD API through seven namespaces: `evadr`, `webgrph`, `skanyr`, `nexus`, `parlyr`, `fetchyr` and `kolektr`, and drive a real browser through `client.browser`. A call's artifact id can be passed to a later call, so a page fetched once is not fetched again.

## Installation

```bash
pip install kloakd-sdk
```

Requires Python 3.9+ and `httpx>=0.27` (installed automatically).

## Quickstart

```python
from kloakd import Kloakd

client = Kloakd(
    api_key="sk-live-...",
    organization_id="your-org-id",
)

# Step 1: Fetch with anti-bot bypass
fetch = client.evadr.fetch("https://books.toscrape.com")
print(f"Fetched via tier {fetch.tier_used}")

# Step 2: Crawl the site hierarchy (waits until the crawl ends or is held)
crawl = client.webgrph.crawl("https://books.toscrape.com", max_depth=2)
print(f"Found {crawl.total_pages} pages")

# Step 3: Extract structured data — reuse the Evadr artifact again
data = client.kolektr.page(
    "https://books.toscrape.com",
    schema={"title": "css:h3 a", "price": "css:p.price_color"},
    item_selector="article.product_pod",   # one record per book
    fetch_artifact_id=fetch.artifact_id,
)
for book in data.records[:3]:
    print(book)
```

## Your organisation and data use

Every route takes your organisation's id. `Kloakd.from_api_key` asks the
API which organisation the key acts for, so the key is all you need;
`whoami()` and `usage()` are not metered:

```python
import os
from kloakd import Kloakd

client = Kloakd.from_api_key(os.environ["KLOAKD_API_KEY"])   # GET /api/v1/auth/whoami
me = client.whoami()
print(me.organization_id, me.plan_tier, me.entitled_modules)

used = client.usage()                                        # GET activity/usage
print(used.gb_used, used.gb_limit, used.gb_remaining, used.by_kind_bytes)
```

`plan_tier` is the billing tier every route applies. `gb_limit` and
`gb_remaining` are None on an unlimited plan; `allowed` is False when new
work would be refused (`reason`, for example `gb_exhausted`). The async
client has the same: `client = await AsyncKloakd.from_api_key(key)`. An
invalid key raises `AuthenticationError`.

## The seven namespaces

| Namespace | Module | Purpose |
|---|---|---|
| `client.evadr` | Evadr | Fetch a page, analyse a site's protection, fetch jobs, proxies |
| `client.webgrph` | Webgrph | Crawl a site and list its pages; crawl, extract and download in one job |
| `client.skanyr` | Skanyr | Site knowledge store: sites, resources, search, history |
| `client.nexus` | Nexus | Analyse a page, synthesise and verify an extraction strategy (`analyze`, `synthesize`, `verify`, `reason`) |
| `client.parlyr` | Parlyr | Conversational NLP → extraction intent |
| `client.fetchyr` | Fetchyr | Authentication, login sessions, MFA, forms, workflows |
| `client.kolektr` | Kolektr | Structured data extraction |

## Artifact Chaining

Artifacts are the composition primitive — the output of one module becomes the input to another:

```
evadr.fetch()    → artifact_id (FETCHED_CONTENT)
  └─→ kolektr.page(fetch_artifact_id=...)       # skip re-fetch

fetchyr.authenticate() → artifact_id (AUTHENTICATED_SESSION)
  └─→ evadr.fetch(session_artifact_id=...)      # authenticated fetch
  └─→ webgrph.crawl(session_artifact_id=...)    # authenticated crawl
  └─→ kolektr.page(session_artifact_id=...)

webgrph.crawl()  → crawl_id (SITE_HIERARCHY)
  └─→ skanyr.site_from_crawl(crawl_id)          # into the site store
```

## Async Client

```python
from kloakd import AsyncKloakd

client = AsyncKloakd(api_key="sk-live-...", organization_id="your-org-id")

async def main():
    fetch = await client.evadr.fetch("https://books.toscrape.com")
    data  = await client.kolektr.page("https://books.toscrape.com",
                                       fetch_artifact_id=fetch.artifact_id)

    # SSE stream: pipeline events (type is pipeline_step, pipeline_error
    # or pipeline_complete)
    async for event in client.webgrph.crawl_stream("https://books.toscrape.com"):
        print(event.type, event.stage_id, event.message, event.progress_pct)
```

The sync and async clients have the same methods with the same arguments.

## Browser sessions and KloakdPage

A browser session is a real browser on Kloakd's crawlers, through a residential exit, that you drive one step at a time. `client.browser.page()` opens one and gives it the common calls of a Playwright `Page`, so moving a script off its own Playwright is mostly an import change:

```python
with client.browser.page("https://example.com", country="US") as page:
    page.fill("input[name=q]", "oolong")   # Playwright selectors: CSS, text=, xpath=, role=
    page.click("text=Search")
    page.press("input[name=q]", "Enter")
    page.select_option("select#size", "Large")
    print(page.title(), page.url)
    page.screenshot(path="shot.png")
    print(page.text())                      # the page as Markdown
```

Each call is one Kloakd step: Kloakd's own browser does the work, so the page sees none of the commands bot checks detect in a client's own DevTools (CDP) connection. A step that pays or deletes raises `ApprovalRequiredError` until a person approves it in the dashboard (Browser sessions); send it again with `client.browser.step(page.session_id, "click", selector=..., approval_id=err.approval_id)`. A step that cannot be done raises `BrowserStepError`.

`AsyncKloakd` has the same calls, awaited: `async with await client.browser.page(url) as page: await page.click("text=Go")`. `client.browser.open()`, `get()`, `step()` and `close()` are the raw routes; `open(cdp=True)` also gives a `connect_url` for your own Playwright, Puppeteer, Stagehand or Browser Use client, and `cdp_protected=True` holds back the commands bot checks detect.

## Error Handling

```python
from kloakd.errors import KloakdError, RateLimitError, AuthenticationError
import time

try:
    result = client.evadr.fetch("https://example.com")
except RateLimitError as e:
    time.sleep(e.retry_after)
except AuthenticationError:
    # Rotate API key
    raise
except KloakdError as e:
    print(f"Error {e.status_code}: {e.message}")
```

**Error types:**

| Class | HTTP | Cause |
|---|---|---|
| `AuthenticationError` | 401 | Invalid or expired API key |
| `PaymentRequiredError` | 402 | The plan's last payment failed |
| `NotEntitledError` | 403 | Plan doesn't include this module (`not_entitled`: `module`) or feature (`tier_access_denied`: `feature`, `current_tier`, `required_tier`). A subclass of `ForbiddenError` |
| `ForbiddenError` | 403 | Any other 403: the key may not access this resource |
| `ConcurrencyLimitError` | 409 | Every work slot of the organisation is in use (`concurrent_limit`, `active_crawls`, `active_requests`, `tier`); not retried. See *Work slots* |
| `CostAcknowledgementRequiredError` | 409 | A dashboard session started a crawl or crawl-extract whose estimate needs consent without `estimate_id` and `cost_acknowledged=True` (`cost_acknowledgement_required`); an `ApiError`, not retried. API keys are not refused |
| `RobotsDisallowedError` | 409 | The site's robots.txt stopped the request (`ROBOTS_DISALLOWED`: `reason`, `host`, `rule`, `url`, `redirected_from`, `terms_version`); not retried. See *robots.txt* |
| `QuotaExceededError` | 429 | GB allocation and top-ups used up (`gb_exhausted`; not retried) |
| `RateLimitError` | 429 | Request rate exceeded (`retry_after`, `reset_at`; retried). With `quota_exhausted` true it is the playground quota (`quota_used`, `quota_limit`, `upgrade_url`), which does not reset and is not retried |
| `UpstreamError` | 502 | Target site unreachable |
| `BillingUnavailableError` | 503 | Usage could not be checked; retried after `retry_after` |
| `CrawlerTaskNotRunError` | 503 | `fetchyr.authenticate`, `detect_forms` or `fill_form` did not run to its end on a crawler (`crawler_task_not_run`: `reason` `no_crawler_free`, `episode_overran`, `episode_task_failed` or `not_run`; `message` is the API's text); an `ApiError`, not retried |
| `RobotsCheckUnavailableError` | 503 | KLOAKD could not read the site's robots.txt (`ROBOTS_CHECK_UNAVAILABLE`: `reason`, `host`); nothing to acknowledge; retried after `retry_after` |
| `RobotsExitsRefusedError` | 503 | Every KLOAKD exit refused to connect to the site, so its robots.txt could not be read (`ROBOTS_CHECK_UNAVAILABLE`, `reason` `exits_refused`); a `RobotsCheckUnavailableError`, nothing to acknowledge, not retried |
| `JobFailedError` / `JobTimeoutError` | — | A handed-off request, fetch job or crawl failed (or expired), or was still running when the wait ran out (`job_id`) |
| `PollUrlRefusedError` | — | A 202's `poll_url` is a full URL not on your base URL (`poll_url`, `allowed_base_url`); it is not polled, so your API key goes nowhere else |
| `ApiError` | 4xx/5xx | Any other API error (a 422 keeps the validation messages). `code` holds the API's error code, for example 409 `invalid_batch_transition` and 503 `dispatch_failed` on the batch calls |

Every error has `message`, `status_code` and `code` (the API's error code,
such as `rate_limited`, or None). A response that is not JSON (a proxy's
error page) does not crash the client: its text becomes the message.

**Retries:** 429 `rate_limited`, 503 `billing_unavailable` and 503
`ROBOTS_CHECK_UNAVAILABLE` (except `exits_refused`) are retried on any
method, after `Retry-After` (or until `reset_at`). Other 5xx answers and
network errors are retried only for GET, HEAD and DELETE: a POST, PUT or
PATCH may already have done its work, so it is never sent twice. At most
`max_retries` attempts (default 3); `timeout` (default 100 s) applies to
each attempt.

**Long requests:** the API answers within about 85 seconds (it sits behind
Cloudflare, which closes requests at 100 s). A request still running then
continues as a job: the API answers HTTP 202 with a `poll_url`. The SDK
follows it and returns the same typed result as a direct answer. This
applies to `evadr.fetch`, `kolektr.page` / `page_all`,
`fetchyr.authenticate`, `detect_forms`, `fill_form`, `detect_mfa`,
`nexus.analyze` and `synthesize` and `client.unified_scrape`. The first poll is after
`poll_interval` seconds (default 3), each later wait half as long again up
to 15 s, for at most `poll_timeout` seconds (default 900); set both on the
client (`Kloakd(..., poll_interval=, poll_timeout=)`), or per call on
`evadr.fetch` and `client.unified_scrape`. A failed job, or one whose result has expired (an hour after
it ends), raises `JobFailedError`; one still running at the timeout raises
`JobTimeoutError` with its `job_id`. Resume it with
`client.wait_for_handoff(e.job_id)` (or read its state once with
`client.get_handoff(job_id)`); a fetch job resumes with
`client.evadr.wait_for_job(e.job_id)`. The default `timeout` of 100 s is
above the API's 85 s wait, so the client receives the 202 rather than
timing out first.

**Work slots:** every metered call (a fetch, an extraction, a crawl start,
...) holds one of the organisation's work slots while it runs; crawls and
batches hold theirs until they end. Free runs 2 at once, Starter 5, Pro 10,
Pro+ 20, Developer 50, Enterprise 100 (the anonymous test keys of the docs
run 2). On Free a call over the limit is answered 409 `concurrent_limit` at
once. On the paid plans it is queued by the API: one that can continue
as a job (the calls listed under *Long requests*) waits for a slot as a
job; any other waits up to 10 seconds and is then answered 409
`concurrent_limit`. The SDK raises it as `ConcurrencyLimitError`. It is
not retried, so wait for one of your calls to finish and try again:

```python
from kloakd import ConcurrencyLimitError

try:
    client.kolektr.page(url, schema={"title": "css:h1"})
except ConcurrencyLimitError as e:
    print(e.tier, e.concurrent_limit, e.active_crawls, e.active_requests)
```

## robots.txt

KLOAKD reads a site's robots.txt before it asks for a page. When the file
disallows the page (`reason` `"disallowed"`), or cannot be read
(`"unreadable"`: the site answered 5xx, timed out or dropped the
connection), the call stops before anything is fetched: the API answers
409 `ROBOTS_DISALLOWED` and the SDK raises `RobotsDisallowedError` with the
`host`, the `reason` and the `rule`. A missing robots.txt allows everything.
A page that redirects is judged again where it ends (`redirected_from` is
then the page you asked for).

To go past a stop, call again with the host named in
`robots_acknowledged_hosts`. By naming a host you confirm you have the
right to access its content despite its robots.txt and accept
responsibility for doing so under the Terms (`terms_version`). KLOAKD
records each acknowledgement (who, the organisation, the host, when, the
reason and the terms version). It counts for that request and those hosts
only: nothing is remembered, so the next request is stopped again unless it
names the host too. The SDK never acknowledges for you and never retries a
stop.

```python
from kloakd import RobotsDisallowedError

url = "https://www.reddit.com/r/Python/"
try:
    page = client.evadr.fetch(url)
except RobotsDisallowedError as e:
    print(e.reason, e.host, e.rule)  # disallowed www.reddit.com Disallow: /
    # Only after you have decided you have the right to access it:
    page = client.evadr.fetch(url, robots_acknowledged_hosts=[e.host])
```

`robots_acknowledged_hosts` (keyword-only, a list of bare host names such as
`www.example.com`, with the port when it is not the scheme's own; at most
50) is taken by every method that fetches a site: `evadr.fetch`,
`fetch_async`, `fetch_stream`, `scan`, `profile`; `kolektr.page`,
`page_all`, `extract_all_api_data` (sent there as a query parameter);
`webgrph.start_crawl`, `crawl`, `crawl_all`, `crawl_stream`,
`estimate_crawl`, `continue_crawl`, `map_site`, `reader_view`,
`start_crawl_extract`, `crawl_extract`, `estimate_crawl_extract`,
`continue_crawl_extract`; `skanyr.sync`; `parlyr.chat`, `chat_stream`;
`client.unified_scrape`, `create_batch_job`, `crawl` and `crawl_stream`
(sent with the crawl and with each page's fetch and extraction). It is
sent only when given; the async client takes it the same way. The API
answers 422 for a value that is not a bare host or for more than 50.

Two 503 answers are not stops and have nothing to acknowledge:
`RobotsCheckUnavailableError` (KLOAKD could not ask; retried after
`retry_after`) and its subclass `RobotsExitsRefusedError` (`reason`
`"exits_refused"`: every one of KLOAKD's exits refused to connect to the
site; not retried, since the exits refuse the site, not the moment).

Past its start page, a crawl skips the pages robots.txt stops and lists
them in its status (`get_crawl_status(...)["robots"]`: `skipped_count`,
`hosts`, `skipped`, `acknowledged_hosts`). A crawl whose start page is
stopped once it is running (where it redirected, say) ends failed with
`error_code` `ROBOTS_DISALLOWED` and the stop in `robots`. A batch item
that robots.txt stops fails with `ROBOTS_DISALLOWED` in its error. None of
these raises.

## Crawls and pages

A crawl maps the site's pages and links; crawl-extract also returns the
items on each page as rows.

### Estimate, then start

Before a crawl or crawl-extract, ask what it would do. The estimate is not
metered (no charge, no work slot):

```python
est = client.webgrph.estimate_crawl("https://example.com", max_depth=2, max_pages=50)
print(est.max_depth, est.max_pages, est.clamped)          # after the plan's limits
print(est.site.sitemap_pages, est.est_pages.low, est.est_pages.high, est.est_pages.source)
print(est.est_duration_s.low, est.est_duration_s.high, est.time_budget_s)
print(est.est_gb, est.gb_remaining, est.warning)
print(est.explanation)

# Start with the values the estimate settled on, or adjust and estimate again
crawl = client.webgrph.crawl("https://example.com", est.max_depth, est.max_pages)

# The same for crawl-extract (needs Kolektr); the duration includes extraction
est = client.webgrph.estimate_crawl_extract("https://example.com", max_pages=50,
                                            extract={"fields": ["title", "price"]})
```

`est_pages.source` is `sitemap`, `homepage_links` or `limit` (only the cap
is known, for example when the site probe failed). `will_hit_page_cap` is
True when the site seems larger than `max_pages`, and `will_exhaust_quota`
when the crawl may use up the data that remains.

A running crawl reports `time_budget_s`, `elapsed_s` and `est_remaining_s`
(`CrawlResult` and `CrawlExtractStatus`; None until the crawl reports them).

### Page extras, the data limit and consent

A page's extras (images, video and audio, fonts, stylesheets and tracking)
are **off by default** on every browser route: only the page's document,
scripts and data are loaded. Include any of them per job with
`include_resources` (from `kloakd.RESOURCE_EXTRAS`). With
`capture_mode="visual"` images and stylesheets are included automatically.
`evadr.fetch`, `fetch_async`, `fetch_stream`, `kolektr.page`,
`page_all` and `extract_html` take `include_resources` too. Estimate with
the job's `capture_mode`: the answer's `include_resources` is the set the
job will load, and `include_resources_locked` the extras it loads whatever
you ask (`images` and `stylesheets` for `visual`).

The estimate says how much data the job may use, what share of the data
that remains that is, what leaving the extras out saves, and the risks.
When `consent_required` is True, pass its `estimate_id` with
`cost_acknowledged=True`. A dashboard session is refused 409
(`CostAcknowledgementRequiredError`) without them. A job started with an
API key is not refused, so a program should check `consent_required`
itself before it starts a large job.

```python
est = client.webgrph.estimate_crawl("https://example.com", max_pages=200,
                                    include_resources=["images"])
d = est.data                                   # None from an older API
print(d.source, d.total_mb.typical, d.total_mb.high)      # megabytes
print(d.saving_mb.typical, d.saving_by_category_mb)       # what the extras cost
print(est.share_of_remaining, est.risks, est.consent_required)

crawl = client.webgrph.crawl(
    "https://example.com",
    max_pages=200,
    include_resources=["images"],
    max_data_mb=est.suggested_max_data_mb,     # stop at this much data
    estimate_id=est.estimate_id,
    cost_acknowledged=est.consent_required,
)
print(crawl.data_used_mb, crawl.max_data_mb, crawl.include_resources)
if crawl.partial_reason == "data_limit":       # kloakd.PARTIAL_DATA_LIMIT
    client.webgrph.continue_crawl(crawl.crawl_id, max_data_mb=200)
```

At the limit no new page is started, pages in flight finish, and the job
ends partial with `partial_reason == "data_limit"`. Without `max_data_mb`
a job has no limit of its own.

### Map first, then choose

`map_site` reads robots.txt, the sitemaps and the start page's links (no
other page fetches; metered like a crawl) and returns the pages by branch.
Crawl the branches you want with `include_paths`, or single pages with
`urls`:

```python
site = client.webgrph.map_site("https://example.com", max_urls=5000)
print(site.source, site.total_urls, site.truncated, site.data_used_mb)
for b in site.branches:                        # sorted by url_count, 3 levels
    print(b.path, b.url_count, b.sample_urls[:2], [c.path for c in b.children])

client.webgrph.crawl("https://example.com", include_paths=["/products/"])
client.webgrph.crawl_extract("https://example.com",
                             urls=["https://example.com/products/1"])   # one page
```

```python
crawl = client.webgrph.crawl("https://example.com")   # waits, then loads every page
if crawl.held:
    print(crawl.message)          # paused for quota; see "Held crawls"
elif not crawl.ok:
    print(crawl.status, crawl.error)
all_pages = crawl.pages
page = client.webgrph.get_crawl_pages(crawl.crawl_id, limit=100)   # one page, by cursor (limit 1-1000)
folders = client.webgrph.crawl_all_pages(crawl.crawl_id, include_grouping=True)
all_records = client.kolektr.page_all("https://example.com")

# Discover, fetch and extract in one call. A page that fails is marked
# failed; billing, plan, key and rate-limit errors are raised.
site = client.crawl("https://example.com", max_depth=2,
                    extract_schema={"title": "css:h1"})
print(site.success, site.error, site.pages_fetched, site.pages_failed)

# Store the crawl as a site, then search it
stored = client.skanyr.site_from_crawl(crawl.crawl_id)
hits = client.skanyr.search("pricing", site_id=stored["site_id"])
zip_bytes = client.skanyr.export_site(stored["site_id"])   # a ZIP archive
```

`max_depth` and `max_pages` are sent only when you give them; left out, the
API uses your plan's default (up to 0.6.0 the SDK sent 3 and 100).

Pages: the list holds every page the crawl found, each under the page it
was found on, and `total_pages` / `max_depth_reached` count those pages,
fetched or not. Whether a page was fetched is its `fetch_status`; the
crawl's `pages_fetched` and `pages_unfetched` count them, so `total_pages`
can be larger than `pages_fetched` (a page found but not fetched, for
example at `max_pages`). In the raw answer of `get_crawl_pages` the list
is `nodes`, and each node's `fetch_status` and `fetch_error` are in its
`metadata`. `include_grouping=True` also lists the tree's grouping
folders, which were never fetched (`PageNode.is_grouping`). `limit` is 1-1000 and a cursor is
the `next_cursor` string of the previous page; anything else raises
`ValueError` before the request (the API would answer 422). A node carries
`fetch_status` (`fetched`, `unfetched` or `not_requested`) and
`fetch_error` when the API sends them. It has no HTTP status code: the
`status_code` and `crawl_parent_url` attributes of 0.6.0 were always None
and are gone.

### Held crawls

When the organisation's quota runs out, a crawl is paused, not failed: its
status is `held_quota`. It keeps its id and resumes by itself when quota
returns (an upgrade, a top-up or a new billing period); a crawl held for 30
days ends `failed` with `error_code == "held_quota_expired"`.

`webgrph.crawl`, `webgrph.wait_for_crawl` and `client.crawl` return a held
crawl; they do not raise and do not poll it to the timeout:

```python
crawl = client.webgrph.crawl("https://example.com")
if crawl.held:                      # status == "held_quota"
    print(crawl.message)            # the API's text; crawl.error is None
    # later, with the same id:
    crawl = client.webgrph.wait_for_crawl(crawl.crawl_id, url="https://example.com")
```

A held crawl has `success` False, `error` None and no pages.
`webgrph.crawl_all` returns an empty list for it (as for a failed crawl),
and `webgrph.crawl_stream` ends. `client.crawl` reports it as
`site.held`, `site.crawl_status`, `site.crawl_id` and `site.message`.
`wait_for_crawl(crawl_id)` waits for any crawl by its id: one started with
`crawl(..., wait=False)`, a held one, or one you continued.

### Partial crawls and `continue_crawl`

A crawl that stopped before it fetched everything still ends `completed`.
The result says what it did:

```python
crawl = client.webgrph.crawl("https://example.com")
print(crawl.is_partial, crawl.partial_reason)
print(crawl.pages_discovered, crawl.pages_fetched, crawl.pages_unfetched)
if crawl.resumable:                 # it stopped at its time budget
    client.webgrph.continue_crawl(crawl.crawl_id)      # queued again, same id
    crawl = client.webgrph.wait_for_crawl(crawl.crawl_id)
```

`continue_crawl` puts the crawl back in the queue to fetch the pages it
left, with a new time budget; pages already fetched are not fetched again.
The API answers 409 (`ApiError`) for a crawl that did not stop at its time
budget (an unknown id included), has not ended, or is already being
continued. Each of these fields is None when the API did not send it.

Continue with more: give a higher `max_pages` (or `max_depth`), clamped to
your plan. A crawl that stopped at `max_pages` can then continue too. A
lower value raises `ApiError` 422 with `code == "continue_cannot_lower"`.
Without options no body is sent and the crawl continues as before. A
crawl-extract job continues the same way, and then extracts the new pages:

```python
client.webgrph.continue_crawl(crawl.crawl_id, max_pages=500)
client.webgrph.continue_crawl_extract(job.job_id, max_pages=500)
status = client.webgrph.wait_for_crawl_extract(job.job_id)
```

The API answers 202 with the job's new limits (`max_pages`, `max_depth`,
`max_data_mb`). Refusals carry their code on `ApiError.code`: 409
`not_continuable`, `already_continuing`, `continue_needs_more_pages` (a
crawl that stopped at `max_pages` needs a larger one),
`continue_needs_more_data` (one that stopped at its data limit needs a
higher `max_data_mb`), and 422 `continue_cannot_lower`.

Extraction schemas are the shorthand `{"field": "css:selector"}` (the
`css:` prefix is optional; a value may also be
`{"selector": ..., "attribute": ..., "type": "list"}`), a list of fields
`[{"name": "link", "selector": "a", "attribute": "href"}]`, or a full
`schema_spec` with `fields`.

### One record per item: `item_selector`

On a list page, `item_selector` (CSS) makes one record per element it
matches, and each field's selector is read inside that element: the first
match gives the value (every match for `type: "list"`), its text or the
named `attribute`; a field with no match in an item is `None`; a field
without a selector reads the item element itself. Without `item_selector`
the result is as before: one record for the page.

```python
books = client.kolektr.page(
    "https://books.toscrape.com",
    schema={
        "title": {"selector": "h3 a", "attribute": "title"},
        "price": "css:p.price_color",
        "url": {"selector": "h3 a", "attribute": "href"},
    },
    item_selector="article.product_pod",
)
print(books.total_records)          # one record per book on the page
print(books.records[0]["title"])

# The same on HTML you already have, and as a full spec for client.crawl()
client.kolektr.extract_html(html, url, schema={"name": "td.name"}, item_selector="tr")
from kloakd import schema_spec
spec = schema_spec({"title": "h3 a"}, item_selector="article.product_pod")
site = client.crawl("https://books.toscrape.com", extract_schema=spec)
```

An empty `item_selector`, or one without fields, raises `ValueError`; an
invalid CSS selector is refused by the API with 422 (`ApiError`).

## Crawl, extract and download

One job crawls a site, extracts every page and keeps the rows for download
(new in 0.7.0). The plan must include Kolektr, and a test key is refused
(403).

```python
job = client.webgrph.start_crawl_extract(
    "https://example.com", max_depth=2, max_pages=200,
    extract={"schema": {"item_selector": "li.product",
                        "fields": [{"name": "title", "selector": "h3"}]}},
)
status = client.webgrph.wait_for_crawl_extract(job.job_id)   # polls to the end
print(status.status, status.pages_extracted, status.items, status.shapes)

# or start and wait in one call (raises JobFailedError when the job fails)
status = client.webgrph.crawl_extract("https://example.com", max_pages=200)

# Rows, a page at a time (limit 1-1000) or all of them
page = client.webgrph.get_crawl_extract_results(job.job_id, limit=500, kind="item")
for row in client.webgrph.iter_crawl_extract_results(job.job_id):
    print(row.page_url, row.data)

# The crawled pages and how each was extracted
failed = client.webgrph.get_crawl_extract_pages(job.job_id, status="failed")

# Download: json, ndjson or csv, streamed to a file ...
saved = client.webgrph.download_crawl_extract(job.job_id, "rows.csv", format="csv")
print(saved.path, saved.bytes, saved.job_status, saved.crawl)
# ... or as a stream
with client.webgrph.export_crawl_extract(job.job_id, format="ndjson") as export:
    for chunk in export.iter_bytes():
        ...

client.webgrph.cancel_crawl_extract(job.job_id)   # 409 (ApiError) once it has ended
```

`extract` is the API's own object: `entity_type`, `fields` (a list of
names) or `schema` (`item_selector` and `fields` of `{name, selector,
attribute, type}`); without it the API chooses what to extract.
`wait_for_crawl_extract` polls every `poll_interval` seconds (default 3) for
at most `poll_timeout` (default 3600) and raises `JobTimeoutError` while the
job still runs; a cancelled job is returned, not raised. A job whose crawl
is held for quota is returned at once too, with `status.held` True and
`status.finished` False (see *Held crawls*); wait for it again later.
`status.crawl` says what the job's crawl did (`status`, `is_partial`,
`partial_reason`, `pages_discovered`, `pages_fetched`, `pages_unfetched`,
`cancelled`, `root_unfetched`, `error`, `error_code`); it is None until the
API sends it. The CSV starts with a UTF-8 byte order mark. A refused
download leaves no file.

### What an export says about its job

An export (`export_crawl_extract`) and a saved file
(`download_crawl_extract`) carry two things read from the response headers:

- `job_status` (`X-Job-Status`): the job's status when the export began. A
  value other than `completed` means the file holds the rows stored so far.
- `crawl` (the `X-Crawl-*` headers): `status`, `is_partial`,
  `partial_reason`, `pages_discovered`, `pages_fetched`, `pages_unfetched`,
  `cancelled`, `root_unfetched`. A value whose header was not sent is None;
  `crawl` itself is None when the response has no `X-Crawl-*` header.

```python
with client.webgrph.export_crawl_extract(job.job_id, format="csv") as export:
    if export.crawl and export.crawl.is_partial:
        print("partial crawl:", export.crawl.partial_reason,
              export.crawl.pages_unfetched, "pages not fetched")
```

A batch job's results download the same way:

```python
client.download_batch_job(batch_job_id, "batch.ndjson", format="ndjson")
with client.export_batch_job(batch_job_id, format="csv") as export:
    data = export.read()
```

A batch export sends neither header: its `job_status` and `crawl` are None.

The async client has the same methods: `await` the calls, `async for` over
`iter_crawl_extract_results`, and
`async with await client.webgrph.export_crawl_extract(job_id) as export:`
with `export.aiter_bytes()`.

## A fetch's stored page

A fetch stores the page it got (its `artifact_id`). Read its metadata, or
download the HTML:

```python
art = client.get_artifact(artifact_id)
print(art.type, art.url, art.final_url, art.status_code, art.verified, art.size_bytes)
html = client.download_artifact(artifact_id).decode("utf-8")   # bytes
```

`type` is `FETCHED_CONTENT` or `DEGRADED_FETCHED_CONTENT`. Only your
organization's fetched pages are served: an unknown id, another
organization's artifact, a session or cookie artifact, or one with no HTML
raises `ApiError` 404 ("Artifact not found"); an id that is not a UUID,
422. The page is the site's own HTML: do not render it unsandboxed.

## Batch jobs

A batch extracts a list of URLs, one item per URL, and holds one work slot
until it ends. It needs a live key (a test key is refused with 403).

`entity_type` and `fields` ask the AI extractor for items of that kind:
it decides the field names itself, and may not use yours. For exact
fields, give CSS selectors instead:
`extraction_config={"selectors": {"title": "h1", "price": ".price"}}`.

```python
batch = client.create_batch_job(
    ["https://shop.example/p/1", "https://shop.example/p/2"],
    entity_type="products",
    fields=["name", "price"],
)

client.pause_batch_job(batch.id)    # items already running finish; the rest wait
client.resume_batch_job(batch.id)   # the waiting items are queued again, each once
state = client.get_batch_job(batch.id)  # status, total_items, completed_items, message

page = client.get_batch_job_results(batch.id, limit=100)
for item in page.results:
    print(item.job_id, item.status, item.extracted_data)

client.cancel_batch_job(batch.id)   # items not yet ended are cancelled; finished ones keep their results
```

- `status` is `pending`, `running`, `paused`, `held_quota`, `completed`,
  `failed` or `cancelled`. Only a running batch can be paused, only a
  paused one resumed, and a batch that has completed or failed cannot be
  cancelled: the API answers 409 and the SDK raises an `ApiError` with
  `code` `invalid_batch_transition` (the message names the batch's status).
- Repeating a call is not an error: pausing a paused batch, resuming a
  running one and cancelling a cancelled one answer the batch as it is.
- `resume_batch_job` can raise a 503 `ApiError` with `code`
  `dispatch_failed`: the items could not be queued and the batch is paused
  again, so call it again. `create_batch_job` raises the same when the
  batch could not be queued; nothing was started. Neither is retried by
  the SDK.
- Creating or resuming over the plan's running batches raises
  `ConcurrencyLimitError`; more URLs than the plan's limit is a 413
  `ApiError` with `code` `batch_too_large`.
- `client.list_batch_jobs(page=1, page_size=20)` lists the organisation's
  batches, newest first. `export_batch_job` and `download_batch_job`
  (above) give the rows as a file.

## Unified scrape

`client.unified_scrape(url, ...)` lets the API choose how to scrape a URL:
level 1 (direct extraction) or level 2 (the Strategy Engine), escalating
when the first fails. It needs a live key whose plan has Kolektr and Nexus
(`ForbiddenError` with `code` `test_key_not_allowed` or
`module_not_entitled` otherwise).

```python
scrape = client.unified_scrape(
    "https://shop.example/list",
    prompt="product names and prices",
    mode="auto",  # or "level1", "level2"
    schema={"name": "product name", "price": "price"},
)
if scrape.auth_required:
    # The URL is behind a login: nothing was scraped.
    # scrape.discovery_id names the auth-chain discovery.
    ...
elif scrape.status == "failed":
    # The scrape failed. success is still True and there is no error text;
    # job_id names no stored job (get_unified_scrape would raise ApiError 404).
    ...
else:
    job = client.get_unified_scrape(scrape.job_id)  # status, level, progress, result, escalation_path
```

Check `status`: when the scrape fails the API still answers with `success`
true and `status` `"failed"`, without the error text, and that answer's
`job_id` names no stored job, so `get_unified_scrape` on it raises
`ApiError` 404.

Arguments: `prompt`, `mode`, `schema`, `options`, `context`, `constraints`,
`session_artifact_id` (a login session), and `poll_interval` /
`poll_timeout` for a request the API hands off (202), which is followed
like every other long request.

The async client has the same batch and unified scrape methods.

## Parlyr — chat

```python
turn = client.parlyr.chat("my-session", "Get book titles from https://books.toscrape.com")
print(turn.response)          # text and clarification content
print(turn.interpretation)    # the plan: url, entity, fields, summary, ...
print(turn.results)           # data of each results event
if not turn.ok:
    print([e.content for e in turn.errors])

for event in client.parlyr.chat_stream("my-session", "Also get prices"):
    print(event.type, event.content, event.data, event.actions)
```

## Fetchyr — RPA & Authentication

```python
# Store credentials once, then log in and produce a reusable session
client.fetchyr.store_credentials("app", username="user@example.com", password="secret")
session = client.fetchyr.authenticate("app", "https://app.example.com/login")

# Detect and handle MFA
mfa = client.fetchyr.detect_mfa("https://app.example.com/mfa",
                                  session_artifact_id=session.artifact_id)
if mfa.mfa_detected:
    challenge = client.fetchyr.submit_mfa(mfa.challenge_id, "123456")

# Detect forms, run workflows, deduplicate records
forms  = client.fetchyr.detect_forms("https://example.com/signup")
seen   = client.fetchyr.check_duplicate("https://example.com/item/1")
```

### Login sessions: your own account

When a fetch, crawl or extraction answers `auth_required`, make a session
from your own account and pass its id as `session_artifact_id`.

```python
# From the cookies of a session in your own browser. cookies and user_agent
# (that browser's navigator.userAgent) are both required for this method.
login = client.fetchyr.start_login_session(
    "https://acme.example/account",
    method="cookies",
    cookies=[{"name": "sid", "value": "...", "domain": "acme.example"}],
    user_agent="Mozilla/5.0 ...",
)
print(login.status, login.cookies_kept, login.cookies_dropped)   # "ready"
page = client.evadr.fetch("https://acme.example/account",
                          session_artifact_id=login.session_artifact_id)

# Or let the API open the site's login (the default method, "interactive")
login = client.fetchyr.start_login_session("https://acme.example/account")
print(login.status, login.discovery_id)        # "waiting_for_login"
state = client.fetchyr.get_auth_chain_status(login.discovery_id)

# A session's status, and lifting a pause
status = client.fetchyr.get_session(login.session_artifact_id)
print(status.status, status.pause_reason, status.requests_this_hour)
if status.status == "paused" and status.pause_reason != "logged_out":
    status = client.fetchyr.resume_session(status.artifact_id)
```

Only the arguments you give are sent. The API answers 422 (`ApiError`) for
method `"cookies"` without cookies or without a user agent, or when none of
the cookies is the site's. `get_session` returns no cookie value.
`resume_session` raises `ApiError` (409) when the session is not paused or
was paused because the site signed it out; log in again then.

## Links

- **Documentation:** https://docs.kloakd.dev/sdk/python
- **API Reference:** https://docs.kloakd.dev/api
- **Dashboard:** https://app.kloakd.dev
- **GitHub:** https://github.com/kloakd-dev/kloakd-sdk-python
- **PyPI:** https://pypi.org/project/kloakd-sdk/

## License

MIT
