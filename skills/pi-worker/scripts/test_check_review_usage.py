#!/usr/bin/env python3
"""Focused mocked tests for the read-only review usage router."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("check_review_usage.py").resolve()
sys.path.insert(0, str(SCRIPT.parent))
import check_review_usage as usage  # noqa: E402


class FakeResponse:
    def __init__(self, body: str | bytes, status: int = 200) -> None:
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self, _limit: int = -1) -> bytes:
        return self.body


def opencode_body(**values: object) -> str:
    windows = ",".join(
        f"{name}:{{usagePercent:{value}}}" for name, value in values.items()
    )
    return f";0x;($R[0]={{value:{{{windows}}}}})"


def deepseek_body(balance: object) -> str:
    return json.dumps({"balance_infos": [{"currency": "USD", "total_balance": balance}]})


class ReviewUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="review-usage-test-"))
        self.config = self.root / "token-plan-monitor.json"
        self.config.write_text(
            json.dumps({"opencode": {"workspaceId": "wrk_test", "cookie": "COOKIE_SENTINEL"}}),
            encoding="utf-8",
        )
        self.config_patch = mock.patch.object(usage, "CONFIG_PATH", self.config)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def tearDown(self) -> None:
        for path in self.root.iterdir():
            path.unlink()
        self.root.rmdir()

    def route(self, timeout: float = 0.01) -> dict[str, object]:
        return usage.check_review_usage(timeout=timeout)

    def auth(self, stdout: str = "DEEPSEEK_KEY_SENTINEL\n", returncode: int = 0) -> mock._patch:
        result = subprocess.CompletedProcess(
            ["pi", "auth", "print-api-key"], returncode, stdout, "auth stderr"
        )
        return mock.patch.object(usage.subprocess, "run", return_value=result)

    def test_opencode_routes_both_pinned_models_when_all_windows_have_quota(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            return_value=FakeResponse(opencode_body(rollingUsage=5, weeklyUsage=20, monthlyUsage=30)),
        ) as urlopen, mock.patch.object(
            usage.subprocess, "run", side_effect=AssertionError("direct auth was not needed")
        ):
            result = self.route()

        self.assertEqual(result["route"], "opencode-go")
        self.assertEqual(
            result["models"],
            {"deepseek": "opencode-go/deepseek-v4-pro", "glm": "opencode-go/glm-5.2"},
        )
        self.assertEqual(result["providers"]["opencode_go"]["status"], "available")
        self.assertEqual(result["providers"]["opencode_go"]["percentages"]["weekly"], 20.0)
        self.assertEqual(urlopen.call_count, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.headers["Cookie"], "auth=COOKIE_SENTINEL")
        self.assertEqual(request.headers["User-agent"], "Mozilla/5.0")

    def test_each_exhausted_opencode_window_uses_direct_fallback(self) -> None:
        for exhausted in usage.WINDOWS:
            with self.subTest(window=exhausted):
                values = {window: (100 if window == exhausted else 10) for window in usage.WINDOWS}
                with mock.patch.object(
                    usage.urllib_request,
                    "urlopen",
                    side_effect=[
                        FakeResponse(opencode_body(**{"rollingUsage": values["5h"], "weeklyUsage": values["weekly"], "monthlyUsage": values["monthly"]})),
                        FakeResponse(deepseek_body("0.50")),
                    ],
                ), self.auth() as auth_run:
                    result = self.route()

                self.assertEqual(result["route"], "deepseek")
                self.assertEqual(result["models"], {"deepseek": "deepseek/deepseek-v4-pro", "glm": None})
                self.assertEqual(result["providers"]["opencode_go"]["reason"], "exhausted_window")
                self.assertEqual(result["providers"]["deepseek"]["balance_available"], True)
                self.assertEqual(auth_run.call_args.args[0], ["pi", "auth", "print-api-key", "--provider", "deepseek"])

    def test_missing_window_is_unavailable(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[FakeResponse(opencode_body(rollingUsage=10, weeklyUsage=20)), FakeResponse(deepseek_body("1"))],
        ), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "missing_window")

    def test_noncanonical_opencode_usage_shapes_fail_closed(self) -> None:
        cases = {
            "hourly alias": opencode_body(hourly=10, weeklyUsage=20, monthlyUsage=30),
            "non-percent fields": ";0x;($R[0]={value:{rollingUsage:{cost:10},weeklyUsage:{amount:20},monthlyUsage:{usage:30}}})",
        }
        for name, body in cases.items():
            with self.subTest(name=name), mock.patch.object(
                usage.urllib_request,
                "urlopen",
                side_effect=[FakeResponse(body), FakeResponse(deepseek_body("1"))],
            ), self.auth():
                result = self.route()

            self.assertEqual(result["route"], "deepseek")
            self.assertEqual(result["providers"]["opencode_go"]["reason"], "missing_window")

    def test_missing_config_skips_opencode_request(self) -> None:
        self.config.unlink()
        with mock.patch.object(usage.urllib_request, "urlopen", return_value=FakeResponse(deepseek_body("1"))) as urlopen, self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "missing_config")
        self.assertEqual(urlopen.call_count, 1)

    def test_malformed_config_is_unavailable(self) -> None:
        self.config.write_text("{not json", encoding="utf-8")
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[FakeResponse(deepseek_body("1"))],
        ), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "malformed_data")

    def test_malformed_opencode_response_is_safe_and_falls_back(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[FakeResponse("not an opencode response"), FakeResponse(deepseek_body("1"))],
        ), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "malformed_data")

    def test_opencode_timeout_is_safe_and_falls_back(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[TimeoutError("COOKIE_SENTINEL"), FakeResponse(deepseek_body("1"))],
        ), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "timeout")

    def test_opencode_api_error_is_safe_and_falls_back(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[FakeResponse("raw provider error", status=503), FakeResponse(deepseek_body("1"))],
        ), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "deepseek")
        self.assertEqual(result["providers"]["opencode_go"]["reason"], "api_error")

    def test_direct_non_positive_balance_returns_no_route(self) -> None:
        self.config.unlink()
        with mock.patch.object(usage.urllib_request, "urlopen", return_value=FakeResponse(deepseek_body("0"))), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "none")
        self.assertEqual(result["models"], {"deepseek": None, "glm": None})
        self.assertEqual(result["providers"]["deepseek"]["reason"], "non_positive_balance")
        self.assertFalse(result["providers"]["deepseek"]["balance_available"])

    def test_direct_malformed_balance_returns_no_route(self) -> None:
        self.config.unlink()
        with mock.patch.object(usage.urllib_request, "urlopen", return_value=FakeResponse('{"balance_infos": []}')), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "none")
        self.assertEqual(result["providers"]["deepseek"]["reason"], "malformed_data")

    def test_direct_timeout_returns_no_route(self) -> None:
        self.config.unlink()
        with mock.patch.object(usage.urllib_request, "urlopen", side_effect=TimeoutError("KEY_SENTINEL")), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "none")
        self.assertEqual(result["providers"]["deepseek"]["reason"], "timeout")

    def test_missing_deepseek_key_returns_no_route_without_balance_request(self) -> None:
        self.config.unlink()
        auth_result = subprocess.CompletedProcess(
            ["pi", "auth", "print-api-key"], 1, "", "KEY_SENTINEL"
        )
        with mock.patch.object(usage.subprocess, "run", return_value=auth_result), mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=AssertionError("balance request was not allowed without a key"),
        ):
            result = self.route()

        self.assertEqual(result["route"], "none")
        self.assertEqual(result["providers"]["deepseek"]["reason"], "missing_key")

    def test_direct_api_error_returns_no_route(self) -> None:
        self.config.unlink()
        with mock.patch.object(usage.urllib_request, "urlopen", return_value=FakeResponse("raw KEY_SENTINEL", status=401)), self.auth():
            result = self.route()

        self.assertEqual(result["route"], "none")
        self.assertEqual(result["providers"]["deepseek"]["reason"], "api_error")

    def test_credentials_and_provider_errors_never_reach_cli_output(self) -> None:
        with mock.patch.object(
            usage.urllib_request,
            "urlopen",
            side_effect=[RuntimeError("COOKIE_SENTINEL"), FakeResponse(deepseek_body("1"))],
        ), mock.patch.object(
            usage.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(
                ["pi"], 0, "DEEPSEEK_KEY_SENTINEL\n", "DEEPSEEK_KEY_SENTINEL stderr"
            ),
        ):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(usage.main([]), 0)

        output = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn("COOKIE_SENTINEL", output)
        self.assertNotIn("DEEPSEEK_KEY_SENTINEL", output)
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(parsed["route"], "deepseek")

    def test_internal_error_emits_fixed_safe_no_route_json(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(
            usage,
            "check_review_usage",
            side_effect=RuntimeError("SECRET_SENTINEL"),
        ), redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(usage.main([]), 1)

        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("SECRET_SENTINEL", stdout.getvalue())
        self.assertEqual(
            json.loads(stdout.getvalue()),
            {
                "route": "none",
                "models": {"deepseek": None, "glm": None},
                "providers": {
                    "opencode_go": {
                        "status": "unavailable",
                        "reason": "internal_error",
                        "percentages": {"5h": None, "weekly": None, "monthly": None},
                    },
                    "deepseek": {
                        "status": "unavailable",
                        "reason": "internal_error",
                        "balance_available": None,
                    },
                },
                "route_reason": "internal_error",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
