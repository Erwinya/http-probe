import io
import json
import sys
import unittest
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
        import urllib.error

        def raise_http(*_args, **_kwargs):
            raise urllib.error.HTTPError(
                "https://example.com", 500, "err", hdrs=None, fp=io.BytesIO(b"")
            )

        with patch("http_probe.urllib.request.urlopen", side_effect=raise_http):
            result = http_probe.probe("https://example.com", timeout=5.0)
        self.assertFalse(result.ok)
        self.assertEqual(result.status, 500)

    def test_expect_status_range_and_codes(self) -> None:
        pred = http_probe.parse_expect_status("200,204,500-501")
        self.assertTrue(pred(200))
        self.assertTrue(pred(204))
        self.assertTrue(pred(500))
        self.assertFalse(pred(201))
        self.assertFalse(pred(None))

    def test_expect_status_rejects_bad_spec(self) -> None:
        with self.assertRaises(SystemExit):
            http_probe.parse_expect_status("20x")
        with self.assertRaises(SystemExit):
            http_probe.parse_expect_status("600")
        with self.assertRaises(SystemExit):
            http_probe.parse_expect_status("400-200")

    def test_probe_respects_custom_expect(self) -> None:
        import urllib.error

        def raise_http(*_args, **_kwargs):
            raise urllib.error.HTTPError(
                "https://example.com", 404, "missing", hdrs=None, fp=io.BytesIO(b"")
            )

        expect = http_probe.parse_expect_status("404")
        with patch("http_probe.urllib.request.urlopen", side_effect=raise_http):
            result = http_probe.probe("https://example.com", timeout=5.0, expect_ok=expect)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, 404)

    def test_cli_rejects_bad_timeout(self) -> None:
        with self.assertRaises(SystemExit):
            http_probe.main(["https://example.com", "--timeout", "0"])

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


if __name__ == "__main__":
    unittest.main()
