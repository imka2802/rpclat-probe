# rpclat-probe

A small measurement tool for JSON-RPC endpoints. It issues the same call
`--samples` times per endpoint, records wall-clock latency around each
request, and reads the returned block height so freshness can be compared
across providers.

Source: https://github.com/imka2802/rpclat-probe

## Motivation

Public and private RPC pools differ in both tail latency and how far behind
they sit relative to the chain head. A single request tells you little; a
handful of repeated samples plus one block height per endpoint is usually
enough to spot a stale or overloaded provider.

## Behaviour

- Endpoints come from a text file: one `url` per line, or `label url`.
- Blank lines and `#` comments are skipped.
- Latency is measured with `time.perf_counter` around the whole
  request/response cycle, so DNS and TLS cost are included.
- Default method is `eth_blockNumber`; hex results are decoded to integers.
- Failed samples are kept rather than dropped, so the error count stays
  visible in the table.
- `lag` is the distance from the highest block observed in the run.
- Exit code is 1 when every sample for at least one endpoint failed.

## Usage

```
rpclat endpoints.txt --samples 5
```

```
endpoint   ok  err    median       p95       head   lag
local       5    0    38.4ms    61.2ms    1844221     0
archive     4    1   112.7ms   190.3ms    1844219     2
```

Add `--json` for machine-readable output and `--db runs.sqlite3` to keep a
history; `store.latest_blocks` then reports the newest height per label.

## Caveats

- Sampling is sequential, so it measures one connection at a time.
- Percentiles over five samples are coarse by construction.
- Only JSON-RPC over HTTP POST is supported.

## Tests

```
python -m unittest discover -s tests -v
```
