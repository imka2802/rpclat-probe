"""Latency and freshness probing for JSON-RPC endpoints.

Network access sits behind a single transport callable so the sampling
logic stays deterministic in tests. Latency covers the full request and
response cycle, including connection setup.
"""

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence
from urllib.parse import urlsplit

DEFAULT_METHOD = "eth_blockNumber"
DEFAULT_TIMEOUT = 4.0
Transport = Callable[[str, bytes, float], bytes]


class ProbeError(RuntimeError):
    """Raised when an endpoint is unreachable or returns a malformed reply."""


@dataclass(frozen=True)
class Endpoint:
    """A single JSON-RPC HTTP endpoint with a short human label."""

    label: str
    url: str


@dataclass
class Sample:
    """One request attempt against an endpoint."""

    latency_ms: float | None
    block: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.latency_ms is not None


def http_transport(url: str, payload: bytes, timeout: float) -> bytes:
    """POST ``payload`` to ``url`` and return the raw response body."""
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProbeError(f"transport failed: {exc}") from exc


def load_endpoints(path: str | Path) -> list[Endpoint]:
    """Parse an endpoints file of ``url`` or ``label url`` lines.

    Blank lines and ``#`` comments are ignored. A bare URL gets a label
    derived from its host so reports stay readable.
    """
    text = Path(path).read_text(encoding="utf-8")
    endpoints: list[Endpoint] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) == 1:
            url = parts[0]
            label = urlsplit(url).netloc or f"endpoint-{len(endpoints) + 1}"
        elif len(parts) == 2:
            label, url = parts
        else:
            raise ValueError(f"cannot parse endpoint line: {raw!r}")
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"unsupported endpoint scheme: {url!r}")
        endpoints.append(Endpoint(label=label, url=url))
    if not endpoints:
        raise ValueError(f"no endpoints found in {path}")
    return endpoints


def parse_block_number(value: object) -> int | None:
    """Decode a hex quantity such as ``0x10d4f`` into an integer."""
    if not isinstance(value, str):
        return None
    try:
        return int(value, 16)
    except ValueError:
        return None


def rpc_call(
    url: str,
    method: str = DEFAULT_METHOD,
    params: Sequence[object] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    transport: Transport = http_transport,
) -> tuple[object, float]:
    """Perform one JSON-RPC call and return ``(result, latency_ms)``."""
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params or [])}
    ).encode("utf-8")
    started = time.perf_counter()
    body = transport(url, payload, timeout)
    latency_ms = (time.perf_counter() - started) * 1000.0
    try:
        decoded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProbeError("response was not valid json") from exc
    if not isinstance(decoded, dict):
        raise ProbeError("response was not a json object")
    if decoded.get("error"):
        raise ProbeError(f"rpc error: {decoded['error']}")
    return decoded.get("result"), latency_ms


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile over ``values``; ``None`` when empty."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = round(fraction * (len(ordered) - 1))
    index = min(len(ordered) - 1, max(0, index))
    return ordered[index]


@dataclass
class EndpointReport:
    """Aggregated samples for one endpoint."""

    label: str
    url: str
    samples: list[Sample] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for sample in self.samples if sample.ok)

    @property
    def error_count(self) -> int:
        return len(self.samples) - self.ok_count

    @property
    def latencies(self) -> list[float]:
        return [s.latency_ms for s in self.samples if s.latency_ms is not None]

    @property
    def median_latency(self) -> float | None:
        return percentile(self.latencies, 0.5)

    @property
    def p95_latency(self) -> float | None:
        return percentile(self.latencies, 0.95)

    @property
    def head_block(self) -> int | None:
        blocks = [s.block for s in self.samples if s.block is not None]
        return max(blocks) if blocks else None

    def to_dict(self) -> dict[str, object]:
        median = self.median_latency
        p95 = self.p95_latency
        return {
            "label": self.label,
            "url": self.url,
            "samples": len(self.samples),
            "ok": self.ok_count,
            "errors": self.error_count,
            "median_ms": None if median is None else round(median, 3),
            "p95_ms": None if p95 is None else round(p95, 3),
            "head_block": self.head_block,
        }


def probe_endpoint(
    endpoint: Endpoint,
    samples: int = 5,
    timeout: float = DEFAULT_TIMEOUT,
    method: str = DEFAULT_METHOD,
    transport: Transport = http_transport,
) -> EndpointReport:
    """Collect ``samples`` attempts against a single endpoint."""
    report = EndpointReport(label=endpoint.label, url=endpoint.url)
    for _ in range(max(1, samples)):
        try:
            result, latency_ms = rpc_call(endpoint.url, method, None, timeout, transport)
        except ProbeError as exc:
            report.samples.append(Sample(latency_ms=None, error=str(exc)))
            continue
        report.samples.append(Sample(latency_ms=latency_ms, block=parse_block_number(result)))
    return report


def block_lag(reports: Sequence[EndpointReport]) -> dict[str, int | None]:
    """Return each label's distance behind the highest head block seen."""
    heads = [report.head_block for report in reports if report.head_block is not None]
    best = max(heads) if heads else None
    lag: dict[str, int | None] = {}
    for report in reports:
        if best is None or report.head_block is None:
            lag[report.label] = None
        else:
            lag[report.label] = best - report.head_block
    return lag
