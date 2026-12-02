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
