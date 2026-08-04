"""rpclat: latency and block freshness probes for JSON-RPC endpoints."""

from .probe import (
    DEFAULT_METHOD,
    DEFAULT_TIMEOUT,
    Endpoint,
    EndpointReport,
    ProbeError,
    block_lag,
    load_endpoints,
    parse_block_number,
    probe_endpoint,
)

__all__ = [
    "DEFAULT_METHOD",
    "DEFAULT_TIMEOUT",
    "Endpoint",
    "EndpointReport",
    "ProbeError",
    "block_lag",
    "load_endpoints",
    "parse_block_number",
    "probe_endpoint",
]

__version__ = "0.1.0"
