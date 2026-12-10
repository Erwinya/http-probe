# http-probe

Lightweight HTTP health probe in pure Python (stdlib only).

Checks status and latency for one or more URLs and can emit a JSON report.

## Status

CLI, configurable expected statuses, unit tests, packaging, and CI.

## Run

```powershell
python src\http_probe.py https://example.com --json
python src\http_probe.py https://example.com --expect-status 200,204,300-399
python src\http_probe.py https://example.com -H "User-Agent: http-probe/0.1" --method HEAD
```

Install locally (optional):

```powershell
pip install -e .
http-probe https://example.com --json
```

Exit codes: `0` when every probe succeeds, `1` when any probe fails.

PowerShell: after a run, check `$LASTEXITCODE` (`0` ok, `1` any failure).

`--expect-status` is a strict comma-separated list of HTTP codes and inclusive
ranges. Codes must be from `100` through `599`; empty entries, reversed ranges,
and malformed values are rejected. An HTTP error such as `404` counts as
successful when it is explicitly accepted.

## Options

| Flag | Default | Meaning |
|------|---------|---------|
| `--timeout` | `5.0` | Finite request timeout greater than zero, in seconds |
| `--method` | `GET` | HTTP method (for example `HEAD`) |
| `-H`, `--header` | none | Repeatable `Name: Value` request header (rejects CR/LF injection) |
| `--expect-status` | `200-399` | Accepted codes/ranges, e.g. `200,204,500-501` |
| `--json` | off | Emit a JSON report |

Only `http` and `https` URLs with a valid host are accepted; other schemes or
malformed URLs are reported as `invalid-url` failures.

## Failure details

Each JSON result includes an `error_kind` field. It is `null` for successful
probes and one of `http`, `timeout`, `network`, `invalid-url`, or `unexpected`
for failures. Timeout messages use the configured duration instead of
platform-specific socket text, which keeps reports consistent across Windows
and Linux.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Requirements

- Python 3.10+
- Standard library only

## License

MIT
