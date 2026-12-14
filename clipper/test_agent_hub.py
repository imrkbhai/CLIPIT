import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from clipper import dashboard


class PaperclipHealthTests(unittest.TestCase):
    def test_health_check_only_requests_local_paperclip_endpoint(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        opener = MagicMock()
        opener.open.return_value = response

        with patch("clipper.workspace_store.urllib.request.build_opener", return_value=opener):
            result = dashboard.paperclip_health_status("http://127.0.0.1:3100/")

        self.assertEqual(result, {"reachable": True, "status": "responded", "http_status": 200})
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:3100/api/health")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 3)

    def test_health_check_rejects_non_local_urls_before_network_access(self):
        with patch("clipper.workspace_store.urllib.request.build_opener") as build_opener:
            with self.assertRaisesRegex(dashboard.BadRequest, "local HTTP"):
                dashboard.paperclip_health_status("https://example.com")

        build_opener.assert_not_called()

    def test_health_check_reports_authentication_without_exposing_response_body(self):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.HTTPError(
            "http://localhost:3100/api/health", 401, "Unauthorized", {}, None,
        )

        with patch("clipper.workspace_store.urllib.request.build_opener", return_value=opener):
            result = dashboard.paperclip_health_status("http://localhost:3100")

        self.assertEqual(result, {
            "reachable": True,
            "status": "authentication_required",
            "http_status": 401,
        })

    def test_health_check_does_not_follow_redirects(self):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.HTTPError(
            "http://localhost:3100/api/health", 302, "Found", {}, None,
        )

        with patch("clipper.workspace_store.urllib.request.build_opener", return_value=opener) as build_opener:
            result = dashboard.paperclip_health_status("http://localhost:3100")

        handler = build_opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://example.com"))
        self.assertEqual(result, {"reachable": True, "status": "redirected", "http_status": 302})

    def test_health_check_rejects_credentials_and_non_root_paths(self):
        for value in ("http://user@localhost:3100", "http://localhost:3100/paperclip"):
            with self.subTest(value=value), self.assertRaises(dashboard.BadRequest):
                dashboard.paperclip_health_status(value)
