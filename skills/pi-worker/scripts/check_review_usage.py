#!/usr/bin/env python3
"""Select a review provider from read-only quota and balance checks."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import socket
import subprocess
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request


DEFAULT_TIMEOUT = 5.0
MAX_RESPONSE_BYTES = 1_000_000
CONFIG_PATH = Path.home() / ".pi" / "agent" / "token-plan-monitor.json"

OPENCODE_ENDPOINT = "https://opencode.ai/_server"
OPENCODE_SERVER_ID = "c7389bd0e731f80f49593e5ee53835475f4e28594dd6bd83eb229bab753498cd"
DEEPSEEK_BALANCE_ENDPOINT = "https://api.deepseek.com/user/balance"

OPENCODE_DEEPSEEK_MODEL = "opencode-go/deepseek-v4-pro"
OPENCODE_GLM_MODEL = "opencode-go/glm-5.2"
DIRECT_DEEPSEEK_MODEL = "deepseek/deepseek-v4-pro"
WINDOWS = ("5h", "weekly", "monthly")


def _empty_percentages() -> dict[str, float | None]:
    return {window: None for window in WINDOWS}


def _state(status: str, reason: str, percentages: dict[str, float | None] | None = None) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "percentages": percentages if percentages is not None else _empty_percentages(),
    }


def _deepseek_state(status: str, reason: str, balance_available: bool | None) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "balance_available": balance_available,
    }


def _has_safe_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and all(
        ord(character) >= 32 and ord(character) != 127 for character in value
    )


def _read_opencode_config(path: Path) -> tuple[tuple[str, str] | None, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "missing_config"
    except (OSError, UnicodeError):
        return None, "missing_config"
    except json.JSONDecodeError:
        return None, "malformed_data"

    if not isinstance(data, dict):
        return None, "malformed_data"
    config = data.get("opencode")
    if config is None:
        return None, "missing_config"
    if not isinstance(config, dict):
        return None, "malformed_data"

    workspace_id = config.get("workspaceId")
    cookie = config.get("cookie")
    if workspace_id is None or cookie is None:
        return None, "missing_config"
    if not _has_safe_text(workspace_id) or not _has_safe_text(cookie):
        return None, "malformed_data"
    return (workspace_id.strip(), cookie.strip()), None


def _opencode_url(workspace_id: str) -> str:
    args = {
        "t": {"t": 9, "i": 0, "l": 1, "a": [{"t": 1, "s": workspace_id}], "o": 0},
        "f": 31,
        "m": [],
    }
    query = urllib_parse.urlencode(
        {"id": OPENCODE_SERVER_ID, "args": json.dumps(args, separators=(",", ":"))},
        quote_via=urllib_parse.quote,
    )
    return f"{OPENCODE_ENDPOINT}?{query}"


def _http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[str | None, str | None]:
    try:
        request = urllib_request.Request(url, headers=headers, method="GET")
        with urllib_request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            if not 200 <= status < 300:
                return None, "api_error"
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except (socket.timeout, TimeoutError):
        return None, "timeout"
    except (urllib_error.HTTPError, urllib_error.URLError, OSError):
        return None, "api_error"
    except Exception:
        return None, "api_error"

    if not isinstance(body, bytes) or len(body) > MAX_RESPONSE_BYTES:
        return None, "malformed_data"
    try:
        return body.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "malformed_data"


def _number(value: object, *, allow_negative: bool) -> float:
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    number = float(value)
    if not math.isfinite(number) or (not allow_negative and number < 0):
        raise ValueError("invalid number")
    return number


def _parse_js_object(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        index = raw.find("$R[0]=")
        if index == -1:
            raise ValueError("missing result")
        start = raw.find("{", index)
        if start == -1:
            raise ValueError("missing object")

        depth = 0
        end = -1
        for position in range(start, len(raw)):
            if raw[position] == "{":
                depth += 1
            elif raw[position] == "}":
                depth -= 1
                if depth == 0:
                    end = position + 1
                    break
        if end == -1:
            raise ValueError("unterminated object")

        literal = raw[start:end].strip()
        literal = re.sub(r"\$R\[\d+\]=", "", literal)
        literal = re.sub(r"\$R\[\d+\]", "null", literal)
        literal = re.sub(r"!0(?=[,}\s])", "true", literal)
        literal = re.sub(r"!1(?=[,}\s])", "false", literal)
        literal = re.sub(r"([{,]\s*)([a-zA-Z_$][\w$]*)(\s*:)", r'\1"\2"\3', literal)
        try:
            parsed = json.loads(literal)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("invalid object") from exc

    if not isinstance(parsed, dict):
        raise ValueError("object required")
    return parsed


def _parse_opencode_percentages(raw: str) -> dict[str, float | None]:
    if "$R[0]=null" in raw:
        raise ValueError("no subscription")

    obj = _parse_js_object(raw)
    inner = obj.get("value") if obj.get("value") is not None else obj
    if not isinstance(inner, dict):
        raise ValueError("invalid value")

    percentages = _empty_percentages()
    sources = {
        "rollingUsage": "5h",
        "weeklyUsage": "weekly",
        "monthlyUsage": "monthly",
    }
    for source, window in sources.items():
        entry = inner.get(source)
        if entry is None:
            continue
        if not isinstance(entry, dict):
            raise ValueError("invalid window")
        value = entry.get("usagePercent")
        if value is not None:
            percentages[window] = _number(value, allow_negative=False)
    return percentages


def _check_opencode(config_path: Path, timeout: float) -> dict[str, Any]:
    credentials, reason = _read_opencode_config(config_path)
    if credentials is None:
        return _state("unavailable", reason or "missing_config")

    workspace_id, cookie = credentials
    raw, reason = _http_get(
        _opencode_url(workspace_id),
        {
            "Cookie": f"auth={cookie}",
            "User-Agent": "Mozilla/5.0",
            "x-server-id": OPENCODE_SERVER_ID,
            "x-server-instance": "server-fn:3",
        },
        timeout,
    )
    if raw is None:
        return _state("unavailable", reason or "api_error")

    try:
        percentages = _parse_opencode_percentages(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _state("unavailable", "malformed_data")

    if any(percentages[window] is None for window in WINDOWS):
        return _state("unavailable", "missing_window", percentages)
    if any(percentages[window] >= 100 for window in WINDOWS if percentages[window] is not None):
        return _state("unavailable", "exhausted_window", percentages)
    return _state("available", "quota_available", percentages)


def _deepseek_api_key(timeout: float) -> tuple[str | None, str | None]:
    try:
        result = subprocess.run(
            ["pi", "auth", "print-api-key", "--provider", "deepseek"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError:
        return None, "missing_key"
    except Exception:
        return None, "api_error"

    if result.returncode != 0 or not isinstance(result.stdout, str):
        return None, "missing_key"
    key = result.stdout.strip()
    if not _has_safe_text(key):
        return None, "missing_key"
    return key, None


def _deepseek_balance(raw: str) -> bool:
    body = json.loads(raw)
    if not isinstance(body, dict) or not isinstance(body.get("balance_infos"), list):
        raise ValueError("invalid balance")

    balances = body["balance_infos"]
    preferred = next((item for item in balances if isinstance(item, dict) and item.get("currency") == "CNY"), None)
    if preferred is None:
        preferred = next((item for item in balances if isinstance(item, dict) and item.get("currency") == "USD"), None)
    if preferred is None:
        preferred = next((item for item in balances if isinstance(item, dict)), None)
    if preferred is None or "total_balance" not in preferred:
        raise ValueError("missing balance")
    return _number(preferred["total_balance"], allow_negative=True) > 0


def _check_deepseek(timeout: float) -> dict[str, Any]:
    key, reason = _deepseek_api_key(timeout)
    if key is None:
        return _deepseek_state("unavailable", reason or "missing_key", None)

    raw, reason = _http_get(
        DEEPSEEK_BALANCE_ENDPOINT,
        {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"},
        timeout,
    )
    if raw is None:
        return _deepseek_state("unavailable", reason or "api_error", None)
    try:
        balance_available = _deepseek_balance(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _deepseek_state("unavailable", "malformed_data", None)
    if not balance_available:
        return _deepseek_state("unavailable", "non_positive_balance", False)
    return _deepseek_state("available", "positive_balance", True)


def check_review_usage(*, config_path: Path | None = None, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    opencode = _check_opencode(config_path or CONFIG_PATH, timeout)
    if opencode["status"] == "available":
        deepseek = _deepseek_state("not_checked", "not_needed", None)
        route = "opencode-go"
        route_reason = "opencode_available"
        models = {"deepseek": OPENCODE_DEEPSEEK_MODEL, "glm": OPENCODE_GLM_MODEL}
    else:
        deepseek = _check_deepseek(timeout)
        if deepseek["status"] == "available":
            route = "deepseek"
            route_reason = "deepseek_fallback"
            models = {"deepseek": DIRECT_DEEPSEEK_MODEL, "glm": None}
        else:
            route = "none"
            route_reason = "no_route"
            models = {"deepseek": None, "glm": None}

    return {
        "route": route,
        "models": models,
        "providers": {"opencode_go": opencode, "deepseek": deepseek},
        "route_reason": route_reason,
    }


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a positive number") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive number")
    return timeout


def _internal_error_result() -> dict[str, Any]:
    return {
        "route": "none",
        "models": {"deepseek": None, "glm": None},
        "providers": {
            "opencode_go": _state("unavailable", "internal_error"),
            "deepseek": _deepseek_state("unavailable", "internal_error", None),
        },
        "route_reason": "internal_error",
    }


def main(argv: list[str] | None = None) -> int:
    try:
        parser = argparse.ArgumentParser(description="Choose a review provider from read-only usage checks.")
        parser.add_argument("--timeout", type=_positive_timeout, default=DEFAULT_TIMEOUT)
        args = parser.parse_args(argv)
        output = json.dumps(check_review_usage(timeout=args.timeout), indent=2, sort_keys=True)
    except Exception:
        output = json.dumps(_internal_error_result(), indent=2, sort_keys=True)
        result = 1
    else:
        result = 0
    print(output)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
