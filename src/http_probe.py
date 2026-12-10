#!/usr/bin/env python3
"""HTTP health probe CLI — latency, status, optional JSON report."""
from __future__ import annotations

import argparse
import json
import math
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Callable


@dataclass
class ProbeResult:
    url: str
    ok: bool
    status: int | None
    elapsed_ms: float
    error: str | None = None
    error_kind: str | None = None
    bytes: int | None = None


def parse_expect_status(spec: str) -> Callable[[int | None], bool]:
    """Parse '200,204,300-399' into a status predicate. Empty/default: 200-399."""
    text = (spec or "").strip()
    if not text:
        return lambda status: status is not None and 200 <= status < 400

    accepted: set[int] = set()
    for part in text.split(","):
        token = part.strip()
        if not token:
            raise SystemExit("--expect-status contains an empty entry")
        if "-" in token:
            if token.count("-") != 1:
                raise SystemExit(f"invalid --expect-status range: {token!r}")
            left, right = token.split("-", 1)
            try:
                start = int(left)
                end = int(right)
            except ValueError as ex:
                raise SystemExit(f"invalid --expect-status range: {token!r}") from ex
            if start > end or start < 100 or end > 599:
                raise SystemExit(f"invalid --expect-status range: {token!r}")
            accepted.update(range(start, end + 1))
        else:
            try:
                code = int(token)
            except ValueError as ex:
                raise SystemExit(f"invalid --expect-status code: {token!r}") from ex
            if code < 100 or code > 599:
                raise SystemExit(f"invalid --expect-status code: {token!r}")
            accepted.add(code)

    if not accepted:
        raise SystemExit("--expect-status must list at least one code or range")

    return lambda status: status is not None and status in accepted


def positive_timeout(value: str) -> float:
    """Parse a finite, positive timeout for argparse."""
    try:
        timeout = float(value)
    except ValueError as ex:
        raise argparse.ArgumentTypeError("timeout must be a number") from ex
    if not math.isfinite(timeout) or timeout <= 0:
        raise argparse.ArgumentTypeError("timeout must be finite and > 0")
    return timeout


def validate_http_url(url: str) -> str:
    """Validate that url is a well-formed http or https URL with a host."""
    if not url or any(ch.isspace() or ord(ch) < 0x20 for ch in url):
        raise ValueError(f"invalid URL: {url!r}")
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if not scheme:
        raise ValueError(f"unknown url type: {url!r}")
    if scheme not in ("http", "https"):
        raise ValueError(f"unsupported URL scheme {scheme!r}; only http and https are allowed")
    if not parsed.hostname:
        raise ValueError(f"URL missing host: {url!r}")
    return url


def validate_http_method(method: str) -> str:
    """Validate and normalize an HTTP method token."""
    normalized = (method or "").strip().upper()
    if not normalized or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) >= 0x7F for ch in normalized):
        raise SystemExit(f"invalid --method: {method!r}")
    return normalized


def parse_headers(raw_headers: list[str] | None) -> dict[str, str]:
    """Parse repeatable 'Name: Value' header arguments and reject header injection."""
    headers: dict[str, str] = {}
    for raw in raw_headers or []:
        if ":" not in raw:
            raise SystemExit(f"invalid --header (expected 'Name: Value'): {raw!r}")
        name, value = raw.split(":", 1)
        name = name.strip()
        value = value.strip()
        if not name or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) >= 0x7F for ch in name):
            raise SystemExit(f"invalid --header name: {raw!r}")
        if any(ch in ("\r", "\n") or ord(ch) < 0x20 for ch in value):
            raise SystemExit(f"invalid --header value: {raw!r}")
        headers[name] = value
    return headers


def _error_result(
    url: str,
    started: float,
    error: str,
    error_kind: str,
) -> ProbeResult:
    elapsed = (time.perf_counter() - started) * 1000.0
    return ProbeResult(
        url=url,
        ok=False,
        status=None,
        elapsed_ms=round(elapsed, 2),
        error=error,
        error_kind=error_kind,
    )


def probe(
    url: str,
    timeout: float,
    method: str = "GET",
    expect_ok: Callable[[int | None], bool] | None = None,
    headers: dict[str, str] | None = None,
) -> ProbeResult:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and > 0")
    if expect_ok is None:
        expect_ok = parse_expect_status("")
    started = time.perf_counter()
    try:
        validated_url = validate_http_url(url)
        req = urllib.request.Request(
            validated_url,
            headers=dict(headers) if headers else {},
            method=method.upper(),
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            elapsed = (time.perf_counter() - started) * 1000.0
            return ProbeResult(
                url=url,
                ok=expect_ok(resp.status),
                status=resp.status,
                elapsed_ms=round(elapsed, 2),
                bytes=len(body),
            )
    except urllib.error.HTTPError as ex:
        elapsed = (time.perf_counter() - started) * 1000.0
        try:
            ok = expect_ok(ex.code)
            return ProbeResult(
                url=url,
                ok=ok,
                status=ex.code,
                elapsed_ms=round(elapsed, 2),
                error=None if ok else str(ex.reason),
                error_kind=None if ok else "http",
            )
        finally:
            ex.close()
    except (TimeoutError, socket.timeout):
        return _error_result(
            url, started, f"timed out after {timeout:g}s", "timeout"
        )
    except urllib.error.URLError as ex:
        if isinstance(ex.reason, (TimeoutError, socket.timeout)):
            return _error_result(
                url, started, f"timed out after {timeout:g}s", "timeout"
            )
        return _error_result(url, started, str(ex.reason), "network")
    except ValueError as ex:
        return _error_result(url, started, str(ex), "invalid-url")
    except Exception as ex:  # noqa: BLE001 - final CLI boundary
        return _error_result(url, started, str(ex), "unexpected")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe HTTP endpoints for status and latency")
    parser.add_argument("urls", nargs="+", help="One or more URLs")
    parser.add_argument("--timeout", type=positive_timeout, default=5.0)
    parser.add_argument("--method", default="GET")
    parser.add_argument(
        "-H",
        "--header",
        action="append",
        default=[],
        metavar="NAME:VALUE",
        help="Custom HTTP header (repeatable), e.g. 'User-Agent: http-probe'",
    )
    parser.add_argument(
        "--expect-status",
        default="",
        help="Accepted statuses, e.g. 200,204,300-399 (default: 200-399)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)
    args.method = validate_http_method(args.method)
    headers = parse_headers(args.header)

    expect_ok = parse_expect_status(args.expect_status)
    results = [probe(url, args.timeout, args.method, expect_ok, headers=headers) for url in args.urls]
    payload: list[dict[str, Any]] = [asdict(r) for r in results]

    if args.json:
        print(json.dumps({"results": payload}, indent=2))
    else:
        for r in results:
            status = r.status if r.status is not None else "-"
            flag = "OK" if r.ok else "FAIL"
            extra = f" error={r.error}" if r.error else f" bytes={r.bytes}"
            print(f"[{flag}] {r.url} status={status} {r.elapsed_ms}ms{extra}")

    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
