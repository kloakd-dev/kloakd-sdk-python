"""One description per API operation, run by the sync and the async namespaces.

Each namespace method builds an operation (method, path, body, query,
parser) and runs it through the transport, so the synchronous and
asynchronous clients cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import (
    Any,
    Callable,
    Dict,
    Generic,
    List,
    Optional,
    Sequence,
    TypeVar,
    cast,
    overload,
)
from urllib.parse import quote

T = TypeVar("T")


@dataclass(frozen=True)
class Op(Generic[T]):
    method: str
    path: str
    body: Optional[Dict[str, Any]]
    params: Optional[Dict[str, Any]]
    parse: Callable[[Any], T]
    follow: bool = False
    #: The path is from the API root (``api/v1/auth/whoami``), not under
    #: the organisation's prefix.
    root: bool = False


def as_dict(raw: Any) -> Dict[str, Any]:
    """A JSON object response (an empty one when the API sent none)."""
    return cast(Dict[str, Any], raw) if isinstance(raw, dict) else {}


def as_list(raw: Any) -> List[Dict[str, Any]]:
    """A JSON array response (an empty one when the API sent none)."""
    return cast(List[Dict[str, Any]], raw) if isinstance(raw, list) else []


@overload
def _Op(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = ...,
    params: Optional[Dict[str, Any]] = ...,
    *,
    follow: bool = ...,
    root: bool = ...,
) -> Op[Dict[str, Any]]: ...


@overload
def _Op(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = ...,
    params: Optional[Dict[str, Any]] = ...,
    *,
    parse: Callable[[Any], T],
    follow: bool = ...,
    root: bool = ...,
) -> Op[T]: ...


def _Op(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    *,
    parse: Optional[Callable[[Any], Any]] = None,
    follow: bool = False,
    root: bool = False,
) -> Op[Any]:
    """``follow``: the route may hand off as a job (202); follow it to the
    result (kloakd/_handoff.py). ``root``: the path is from the API root,
    not under ``/api/v1/organizations/{org}``."""
    return Op(method, path, body, params, parse or as_dict, follow, root)


def seg(value: Any) -> str:
    """One URL path segment, percent-encoded (``/`` and ``?`` included), as
    encodeURIComponent does. The API decodes it before routing, so a value
    such as an API endpoint URL arrives whole."""
    return quote(str(value), safe="")


def compact(values: Dict[str, Any]) -> Dict[str, Any]:
    """The entries whose value is not None (optional fields left out)."""
    return {k: v for k, v in values.items() if v is not None}


#: The request field that acknowledges a robots.txt stop (kobe-scraper
#: core/compliance/robots.py ``ACK_FIELD``).
ROBOTS_ACK_FIELD = "robots_acknowledged_hosts"


def with_robots_ack(
    body: Dict[str, Any], hosts: Optional[Sequence[str]]
) -> Dict[str, Any]:
    """``body`` with ``robots_acknowledged_hosts`` set when ``hosts`` names any.

    The hosts are sent as given: the API checks them (bare host names, at
    most 50; 422 otherwise). An acknowledgement counts for that request only.
    """
    if hosts:
        body[ROBOTS_ACK_FIELD] = list(hosts)
    return body


def run(transport: Any, op: Op[T]) -> T:
    if op.root:
        return op.parse(transport.request_root(op.method, op.path, params=op.params))
    if op.follow:
        return op.parse(transport.post_following(op.path, op.body))
    return op.parse(
        transport.request(op.method, op.path, json_body=op.body, params=op.params)
    )


async def arun(transport: Any, op: Op[T]) -> T:
    if op.root:
        return op.parse(await transport.request_root(op.method, op.path, params=op.params))
    if op.follow:
        return op.parse(await transport.post_following(op.path, op.body))
    return op.parse(
        await transport.request(op.method, op.path, json_body=op.body, params=op.params)
    )
