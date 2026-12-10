import argparse
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import http_probe  # noqa: E402


class ProbeTests(unittest.TestCase):
    def test_probe_success(self) -> None:
        class Resp:
            status = 200

            def read(self) -> bytes:
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("http_probe.urllib.request.urlopen", return_value=Resp()):
            result = http_probe.probe("https://example.com", timeout=5.0)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, 200)
        self.assertEqual(result.bytes, 2)

    def test_probe_http_error(self) -> None:
        def raise_http(*_args, **_kwargs):
            raise urllib.error.HTTPError(
                "https://example.com", 500, "err", hdrs=None, fp=io.BytesIO(b"")
            )

        with patch("http_probe.urllib.request.urlopen", side_effect=raise_http):
            result = http_probe.probe("https://example.com", timeout=5.0)
        self.assertFalse(result.ok)
        self.assertEqual(result.status, 500)
        self.assertEqual(result.error_kind, "http")
        self.assertEqual(result.error, "err")

    def test_expect_status_range_and_codes(self) -> None:
        pred = http_probe.parse_expect_status("200,204,500-501")
        self.assertTrue(pred(200))
        self.assertTrue(pred(204))
        self.assertTrue(pred(500))
        self.assertFalse(pred(201))
        self.assertFalse(pred(None))

    def test_expect_status_rejects_bad_spec(self) -> None:
        for spec in ("20x", "600", "400-200", "200,", ",200", "200--204"):
            with self.subTest(spec=spec), self.assertRaises(SystemExit):
                http_probe.parse_expect_status(spec)

    def test_probe_respects_custom_expect(self) -> None:
        def raise_http(*_args, **_kwargs):
            raise urllib.error.HTTPError(
                "https://example.com", 404, "missing", hdrs=None, fp=io.BytesIO(b"")
            )

        expect = http_probe.parse_expect_status("404")
        with patch("http_probe.urllib.request.urlopen", side_effect=raise_http):
            result = http_probe.probe("https://example.com", timeout=5.0, expect_ok=expect)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, 404)
        self.assertIsNone(result.error)
        self.assertIsNone(result.error_kind)

    def test_positive_timeout_rejects_non_finite_and_non_positive(self) -> None:
        for value in ("0", "-1", "nan", "inf", "-inf", "not-a-number"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                http_probe.positive_timeout(value)

    def test_probe_rejects_invalid_direct_timeout(self) -> None:
        for timeout in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                http_probe.probe("https://example.com", timeout=timeout)

    def test_probe_classifies_direct_timeout(self) -> None:
        with patch(
            "http_probe.urllib.request.urlopen",
            side_effect=TimeoutError("platform-specific text"),
        ):
            result = http_probe.probe("https://example.com", timeout=1.5)
        self.assertFalse(result.ok)
        self.assertEqual(result.error_kind, "timeout")
        self.assertEqual(result.error, "timed out after 1.5s")

    def test_probe_classifies_wrapped_timeout(self) -> None:
        wrapped = urllib.error.URLError(TimeoutError("platform-specific text"))
        with patch("http_probe.urllib.request.urlopen", side_effect=wrapped):
            result = http_probe.probe("https://example.com", timeout=2.0)
        self.assertEqual(result.error_kind, "timeout")
        self.assertEqual(result.error, "timed out after 2s")

    def test_probe_classifies_network_error(self) -> None:
        with patch(
            "http_probe.urllib.request.urlopen",
            side_effect=urllib.error.URLError("name resolution failed"),
        ):
            result = http_probe.probe("https://example.com", timeout=2.0)
        self.assertEqual(result.error_kind, "network")
        self.assertEqual(result.error, "name resolution failed")

    def test_probe_classifies_invalid_url(self) -> None:
        result = http_probe.probe("not-a-url", timeout=2.0)
        self.assertFalse(result.ok)
        self.assertEqual(result.error_kind, "invalid-url")
        self.assertIn("unknown url type", result.error or "")

    def test_validate_http_url_rejects_non_http_and_malformed(self) -> None:
        for url in (
            "",
            "file:///etc/passwd",
            "ftp://example.com/resource",
            "https://",
            "http://example.com/path with space",
            "https://example.com/\r\nX-Injected: 1",
        ):
            with self.subTest(url=url):
                result = http_probe.probe(url, timeout=2.0)
                self.assertFalse(result.ok)
                self.assertEqual(result.error_kind, "invalid-url")

    def test_validate_http_method(self) -> None:
        self.assertEqual(http_probe.validate_http_method("head"), "HEAD")
        for bad in ("", "   ", "GET /", "GET\r\nX"):
            with self.subTest(method=bad), self.assertRaises(SystemExit):
                http_probe.validate_http_method(bad)

    def test_parse_headers_valid_and_invalid(self) -> None:
        parsed = http_probe.parse_headers(
            ["User-Agent: http-probe/1.0", "X-Env: staging:eu"]
        )
        self.assertEqual(
            parsed,
            {"User-Agent": "http-probe/1.0", "X-Env": "staging:eu"},
        )
        for bad in (
            "NoColonHeader",
            ": missing-name",
            "Bad Name: value",
            "X-Test: bad\r\nvalue",
        ):
            with self.subTest(header=bad), self.assertRaises(SystemExit):
                http_probe.parse_headers([bad])

    def test_probe_sends_custom_headers(self) -> None:
        captured = {}

        class Resp:
            status = 200

            def read(self) -> bytes:
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout):
            captured["headers"] = dict(req.header_items())
            captured["method"] = req.get_method()
            return Resp()

        with patch("http_probe.urllib.request.urlopen", side_effect=fake_urlopen):
            result = http_probe.probe(
                "https://example.com/health",
                timeout=3.0,
                method="HEAD",
                headers={"X-Probe-Id": "abc123"},
            )
        self.assertTrue(result.ok)
        self.assertEqual(captured["method"], "HEAD")
        self.assertEqual(captured["headers"].get("X-probe-id"), "abc123")

    def test_cli_accepts_repeatable_headers(self) -> None:
        seen_headers = []

        class Resp:
            status = 204

            def read(self) -> bytes:
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout):
            seen_headers.append(dict(req.header_items()))
            return Resp()

        with patch("http_probe.urllib.request.urlopen", side_effect=fake_urlopen):
            with patch("sys.stdout", new_callable=io.StringIO):
                code = http_probe.main(
                    [
                        "https://example.com",
                        "-H",
                        "X-One: 1",
                        "--header",
                        "X-Two: 2",
                        "--expect-status",
                        "204",
                    ]
                )
        self.assertEqual(code, 0)
        self.assertEqual(seen_headers[0].get("X-one"), "1")
        self.assertEqual(seen_headers[0].get("X-two"), "2")

    def test_cli_rejects_bad_timeout(self) -> None:
        for timeout in ("0", "nan", "inf"):
            with (
                self.subTest(timeout=timeout),
                patch("sys.stderr", new_callable=io.StringIO),
                self.assertRaises(SystemExit),
            ):
                http_probe.main(["https://example.com", "--timeout", timeout])

    def test_cli_json_and_multi_url_exit(self) -> None:
        class Resp:
            status = 200

            def read(self) -> bytes:
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("http_probe.urllib.request.urlopen", return_value=Resp()):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                code = http_probe.main(
                    [
                        "https://a.example",
                        "https://b.example",
                        "--json",
                        "--expect-status",
                        "200",
                    ]
                )
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(len(payload["results"]), 2)
        self.assertIn("error_kind", payload["results"][0])


if __name__ == "__main__":
    unittest.main()
