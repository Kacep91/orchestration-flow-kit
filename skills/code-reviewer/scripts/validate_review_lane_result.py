#!/usr/bin/env python3
"""Validate structured review lanes and compute fail-closed lane groups."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping, Sequence
import json
import math
from pathlib import Path
import re
import sys
from typing import Any


SCHEMA = "ofk.review-lane-result.v1"
ACCEPTANCE_SCHEMA = "ofk.review-acceptance.v1"
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
STOP_REASONS = frozenset(("pending", "stop", "length", "toolUse", "error", "aborted", "deferred"))
MAX_STOP_REASON_LENGTH = 32
KINDS = ("pre_mortem", "code_review")
SEVERITIES = ("BLOCKER", "HIGH", "MEDIUM", "LOW")
SEVERITY_RANK = {severity: index for index, severity in enumerate(SEVERITIES)}
LANES = ("sol", "deepseek", "glm")
MODES = ("premortem", "simple", "ordinary", "strong")
ROUTES = ("native", "opencode", "direct", "none")
PRE_MORTEM_VERDICTS = ("PASS", "REVISE", "BLOCK")
CODE_REVIEW_VERDICTS = ("APPROVED", "NEEDS_CHANGES", "BLOCKED")
GATE_ACCEPTED_VERDICTS = frozenset((PRE_MORTEM_VERDICTS[0], CODE_REVIEW_VERDICTS[0]))
EXIT_VALIDATION_ERROR = 1
EXIT_GATE_REJECTION = 2
ROUTE_ALIASES = {
    "opencode-go": "opencode",
    "opencode_go": "opencode",
    "open-code": "opencode",
    "deepseek": "direct",
}
PINNED_MODELS = {
    "sol": ("gpt-5.6-sol", "openai-codex/gpt-5.6-sol"),
    "deepseek": ("opencode-go/deepseek-v4-pro", "deepseek/deepseek-v4-pro"),
    "glm": ("opencode-go/glm-5.2",),
}

REPORT_KEYS = frozenset(
    (
        "schema",
        "kind",
        "task_id",
        "revision",
        "round",
        "mode",
        "lane",
        "findings",
        "verdict",
    )
)
PRE_MORTEM_FINDING_KEYS = frozenset(
    (
        "id",
        "severity",
        "symptom",
        "causal_mechanism",
        "proof_operation",
        "smallest_mitigation",
        "blast_radius",
        "rollback_implication",
        "evidence",
    )
)
CODE_REVIEW_FINDING_KEYS = frozenset(
    ("id", "severity", "location", "risk", "causality", "evidence", "first_fix")
)
METADATA_REQUIRED_KEYS = frozenset(
    ("status", "exit_code", "output_published", "model", "response")
)
RESPONSE_REQUIRED_KEYS = frozenset(("api", "provider", "model", "stopReason"))


class ReviewValidationError(ValueError):
    """Raised when a lane report or transport metadata is not accepted."""


# Compatibility aliases make the failure type easy to discover for callers.
ValidationError = ReviewValidationError
LaneResultError = ReviewValidationError


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ReviewValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ReviewValidationError(f"non-finite JSON number: {value}")


def _validate_json_values(value: Any, field: str = "JSON") -> None:
    if isinstance(value, str):
        if "\x00" in value:
            raise ReviewValidationError(f"{field} must not contain NUL")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ReviewValidationError(f"{field} must contain valid UTF-8") from exc
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ReviewValidationError(f"{field} must not contain non-finite numbers")
    if isinstance(value, dict):
        for key, child in value.items():
            _validate_json_values(key, f"{field} key")
            _validate_json_values(child, f"{field}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_json_values(child, f"{field}[{index}]")


def _object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReviewValidationError(f"{field} must be an object")
    return value


def _keys(value: Mapping[str, Any], allowed: frozenset[str], required: frozenset[str], field: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ReviewValidationError(f"unknown {field} key(s): {', '.join(unknown)}")
    missing = sorted(required - set(value))
    if missing:
        raise ReviewValidationError(f"missing {field} key(s): {', '.join(missing)}")


def _string(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ReviewValidationError(f"{field} must be a string")
    if not value.strip():
        raise ReviewValidationError(f"{field} must not be empty or whitespace-only")
    if "\x00" in value:
        raise ReviewValidationError(f"{field} must not contain NUL")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ReviewValidationError(f"{field} must contain valid UTF-8") from exc
    return value


def _identifier(value: Any, field: str) -> str:
    value = _string(value, field)
    if not IDENTIFIER_RE.fullmatch(value):
        raise ReviewValidationError(
            f"{field} must match [A-Za-z0-9][A-Za-z0-9._-]*"
        )
    return value


def _positive_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ReviewValidationError(f"{field} must be a positive integer")
    return value


def _nonempty_string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ReviewValidationError(f"{field} must be a non-empty list")
    result = [_string(item, f"{field}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ReviewValidationError(f"{field} must not contain duplicate values")
    return result


def _read_json(path: Path) -> Any:
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise ReviewValidationError(f"JSON file not found: {path}") from exc
    except OSError as exc:
        raise ReviewValidationError(f"cannot read JSON file: {path}") from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReviewValidationError(f"JSON file is not UTF-8: {path}") from exc
    if text.lstrip().startswith(("```", "~~~")):
        raise ReviewValidationError("Markdown fences are not valid lane JSON")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_constant=_reject_json_constant,
        )
    except ReviewValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ReviewValidationError(f"invalid JSON: {exc.msg}") from exc
    _validate_json_values(value)
    return value


def load_json(value: str | bytes | Path | Mapping[str, Any] | Sequence[Any]) -> Any:
    """Load strict JSON from a path or JSON value.

    Mapping and sequence inputs are copied through the same recursive checks; callers that
    need duplicate-key detection should pass the original JSON text or a file path.
    """

    if isinstance(value, Path):
        return _read_json(value)
    if isinstance(value, bytes):
        try:
            text = value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ReviewValidationError("JSON input is not UTF-8") from exc
        if text.lstrip().startswith(("```", "~~~")):
            raise ReviewValidationError("Markdown fences are not valid lane JSON")
        try:
            parsed = json.loads(
                text,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_json_constant,
            )
        except ReviewValidationError:
            raise
        except json.JSONDecodeError as exc:
            raise ReviewValidationError(f"invalid JSON: {exc.msg}") from exc
        _validate_json_values(parsed)
        return parsed
    if isinstance(value, str):
        candidate = Path(value)
        try:
            if candidate.is_file():
                return _read_json(candidate)
        except OSError:
            pass
        return load_json(value.encode("utf-8"))
    if isinstance(value, (dict, list, tuple)):
        _validate_json_values(value)
        return value
    raise ReviewValidationError("JSON input must be a path, JSON text, or JSON value")


def load_strict_json(value: str | bytes | Path | Mapping[str, Any] | Sequence[Any]) -> Any:
    """Public name for the strict JSON loader."""

    return load_json(value)


def _normalize_route(value: Any, field: str = "route") -> str:
    route = _string(value, field)
    route = ROUTE_ALIASES.get(route, route)
    if route not in ROUTES:
        raise ReviewValidationError(f"{field} must be one of {', '.join(ROUTES)}")
    return route


def _validate_evidence(value: Any, field: str) -> list[str]:
    return _nonempty_string_list(value, field)


def _validate_finding(value: Any, kind: str, index: int) -> dict[str, Any]:
    field = f"findings[{index}]"
    finding = _object(value, field)
    allowed = PRE_MORTEM_FINDING_KEYS if kind == "pre_mortem" else CODE_REVIEW_FINDING_KEYS
    _keys(finding, allowed, allowed, field)
    normalized = {
        "id": _identifier(finding["id"], f"{field}.id"),
        "severity": _string(finding["severity"], f"{field}.severity"),
    }
    if normalized["severity"] not in SEVERITIES:
        raise ReviewValidationError(f"{field}.severity must be one of {', '.join(SEVERITIES)}")
    if kind == "pre_mortem":
        for name in (
            "symptom",
            "causal_mechanism",
            "proof_operation",
            "smallest_mitigation",
            "blast_radius",
            "rollback_implication",
        ):
            normalized[name] = _string(finding[name], f"{field}.{name}")
    else:
        for name in ("location", "risk", "causality", "first_fix"):
            normalized[name] = _string(finding[name], f"{field}.{name}")
    normalized["evidence"] = _validate_evidence(finding["evidence"], f"{field}.evidence")
    return normalized


def _validate_findings(value: Any, kind: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ReviewValidationError("findings must be a list")
    findings = [_validate_finding(item, kind, index) for index, item in enumerate(value)]
    ids = [finding["id"] for finding in findings]
    if len(ids) != len(set(ids)):
        raise ReviewValidationError("findings must not contain duplicate IDs")
    ranks = [SEVERITY_RANK[finding["severity"]] for finding in findings]
    if ranks != sorted(ranks):
        raise ReviewValidationError("findings must be ordered from highest to lowest severity")
    return findings


def _expected_verdict(kind: str, finding_count: int, highest_severity: str | None) -> str:
    if kind == "pre_mortem":
        if not finding_count:
            return "PASS"
        return "BLOCK" if highest_severity == "BLOCKER" else "REVISE"
    if not finding_count:
        return "APPROVED"
    return "BLOCKED" if highest_severity == "BLOCKER" else "NEEDS_CHANGES"


def validate_report(
    report: str | bytes | Path | Mapping[str, Any],
    *,
    task_id: str | None = None,
    revision: int | None = None,
    round: int | None = None,
    expected_round: int | None = None,
    mode: str | None = None,
    lane: str | None = None,
    kind: str | None = None,
    metadata: str | bytes | Path | Mapping[str, Any] | None = None,
    route: str | None = None,
    expected_model: str | None = None,
) -> dict[str, Any]:
    """Validate and normalize one lane report.

    Optional expected values let a caller bind an otherwise valid report to its task packet.
    """

    value = load_json(report)
    result = _object(value, "report")
    _keys(result, REPORT_KEYS, REPORT_KEYS, "report")
    if result["schema"] != SCHEMA:
        raise ReviewValidationError(f"report.schema must be {SCHEMA}")
    result_kind = _string(result["kind"], "report.kind")
    if result_kind not in KINDS:
        raise ReviewValidationError("report.kind must be pre_mortem or code_review")
    result_task_id = _identifier(result["task_id"], "report.task_id")
    result_revision = _positive_integer(result["revision"], "report.revision")
    result_round = _positive_integer(result["round"], "report.round")
    result_mode = _string(result["mode"], "report.mode")
    result_lane = _string(result["lane"], "report.lane")
    if result_mode not in MODES:
        raise ReviewValidationError(f"report.mode must be one of {', '.join(MODES)}")
    if result_lane not in LANES:
        raise ReviewValidationError(f"report.lane must be one of {', '.join(LANES)}")
    if result_mode == "premortem":
        if result_kind != "pre_mortem" or result_lane not in {"sol", "deepseek"}:
            raise ReviewValidationError("premortem reports require pre_mortem kind and sol/deepseek lane")
    elif result_kind != "code_review":
        raise ReviewValidationError("code_review is required for code-review modes")
    elif result_mode == "simple" and result_lane != "sol":
        raise ReviewValidationError("simple reports require the sol lane")
    elif result_mode == "ordinary" and result_lane not in {"sol", "deepseek"}:
        raise ReviewValidationError("ordinary reports require sol or deepseek lane")
    elif result_mode == "strong" and result_lane not in LANES:
        raise ReviewValidationError("strong reports require sol, deepseek, or glm lane")

    if task_id is not None and result_task_id != _identifier(task_id, "expected task_id"):
        raise ReviewValidationError("report.task_id does not match expected task")
    if revision is not None and result_revision != _positive_integer(revision, "expected revision"):
        raise ReviewValidationError("report.revision does not match expected revision")
    expected_round_value = expected_round if expected_round is not None else round
    if expected_round_value is not None and result_round != _positive_integer(
        expected_round_value, "expected round"
    ):
        raise ReviewValidationError("report.round does not match expected round")
    if mode is not None and result_mode != _string(mode, "expected mode"):
        raise ReviewValidationError("report.mode does not match expected mode")
    if lane is not None and result_lane != _string(lane, "expected lane"):
        raise ReviewValidationError("report.lane does not match expected lane")
    if kind is not None and result_kind != _string(kind, "expected kind"):
        raise ReviewValidationError("report.kind does not match expected kind")

    findings = _validate_findings(result["findings"], result_kind)
    verdict = _string(result["verdict"], "report.verdict")
    allowed_verdicts = PRE_MORTEM_VERDICTS if result_kind == "pre_mortem" else CODE_REVIEW_VERDICTS
    if verdict not in allowed_verdicts:
        raise ReviewValidationError(
            f"report.verdict must be one of {', '.join(sorted(allowed_verdicts))}"
        )
    highest = findings[0]["severity"] if findings else None
    expected_verdict = _expected_verdict(result_kind, len(findings), highest)
    if verdict != expected_verdict:
        raise ReviewValidationError(
            f"report.verdict is inconsistent with findings; expected {expected_verdict}"
        )
    if metadata is not None:
        validate_transport_metadata(
            metadata,
            lane=result_lane,
            route=route,
            expected_model=expected_model,
        )

    return {
        "schema": SCHEMA,
        "kind": result_kind,
        "task_id": result_task_id,
        "revision": result_revision,
        "round": result_round,
        "mode": result_mode,
        "lane": result_lane,
        "findings": findings,
        "verdict": verdict,
    }


def validate_lane_report(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Compatibility alias for report validation."""

    return validate_report(*args, **kwargs)


def _validate_stop_reason(value: Any) -> str:
    value = _string(value, "metadata.response.stopReason")
    if len(value) > MAX_STOP_REASON_LENGTH:
        raise ReviewValidationError(
            f"metadata.response.stopReason must be at most {MAX_STOP_REASON_LENGTH} characters"
        )
    if value not in STOP_REASONS:
        raise ReviewValidationError("metadata.response.stopReason is undocumented")
    return value


def validate_transport_metadata(
    metadata: str | bytes | Path | Mapping[str, Any],
    *,
    lane: str | None = None,
    route: str | None = None,
    expected_model: str | None = None,
) -> dict[str, Any]:
    """Validate the success and pinned-model facts emitted by ``run_pi_worker.py``."""

    value = load_json(metadata)
    result = _object(value, "metadata")
    _keys(result, frozenset(result), METADATA_REQUIRED_KEYS, "metadata")
    if result["status"] != "success":
        raise ReviewValidationError("metadata.status must be success")
    if isinstance(result["exit_code"], bool) or result["exit_code"] != 0:
        raise ReviewValidationError("metadata.exit_code must be zero")
    if result["output_published"] is not True:
        raise ReviewValidationError("metadata.output_published must be true")
    requested_model = _string(result["model"], "metadata.model")
    response = _object(result["response"], "metadata.response")
    _keys(response, frozenset(response), RESPONSE_REQUIRED_KEYS, "metadata.response")
    _string(response["api"], "metadata.response.api")
    response_provider = _string(response["provider"], "metadata.response.provider")
    response_model = _string(response["model"], "metadata.response.model")
    if _validate_stop_reason(response["stopReason"]) != "stop":
        raise ReviewValidationError("metadata.response.stopReason must be stop")

    if lane is not None and lane not in LANES:
        raise ReviewValidationError(f"metadata lane must be one of {', '.join(LANES)}")
    normalized_route = None if route is None else _normalize_route(route, "metadata route")
    if expected_model is not None:
        expected_model = _string(expected_model, "expected model")
        if requested_model != expected_model:
            raise ReviewValidationError("metadata.model is not the pinned model")
    elif lane is not None and normalized_route not in {None, "none"}:
        allowed_models = PINNED_MODELS[lane]
        if normalized_route == "direct" and lane == "deepseek":
            allowed_models = ("deepseek/deepseek-v4-pro",)
        elif normalized_route in {"native", "opencode"} and lane == "deepseek":
            allowed_models = ("opencode-go/deepseek-v4-pro",)
        if requested_model not in allowed_models:
            raise ReviewValidationError(
                f"metadata.model is not pinned for {lane}/{route}: {requested_model}"
            )
    requested_provider, separator, requested_model_name = requested_model.partition("/")
    if separator and (
        response_provider != requested_provider or response_model != requested_model_name
    ):
        raise ReviewValidationError("metadata response identity does not match metadata.model")
    normalized = dict(result)
    normalized["response"] = dict(response)
    return normalized


def _required_lanes(mode: str, route: str) -> tuple[str, ...]:
    if mode == "simple":
        return ("sol",)
    if mode in {"premortem", "ordinary"}:
        return ("sol", "deepseek")
    if route == "direct":
        return ("sol", "deepseek")
    return ("sol", "deepseek", "glm")


def _group_verdict(mode: str, reports: Iterable[dict[str, Any]], complete: bool) -> str:
    if not complete:
        return "INCOMPLETE"
    if mode == "premortem":
        verdicts = [report["verdict"] for report in reports]
        if "BLOCK" in verdicts:
            return "BLOCK"
        if "REVISE" in verdicts:
            return "REVISE"
        return "PASS"
    verdicts = [report["verdict"] for report in reports]
    if "BLOCKED" in verdicts:
        return "BLOCKED"
    if "NEEDS_CHANGES" in verdicts:
        return "NEEDS_CHANGES"
    return "APPROVED"


def _group_inputs(value: Any) -> dict[str, Any]:
    """Normalize accepted group input shapes to lane -> {report, metadata}."""

    if isinstance(value, list):
        entries = value
    elif isinstance(value, dict):
        if "lanes" in value:
            entries = value["lanes"]
        elif "reports" in value:
            entries = value["reports"]
        else:
            entries = value
    else:
        raise ReviewValidationError("group lanes must be an object or list")

    result: dict[str, Any] = {}
    if isinstance(entries, list):
        for index, entry in enumerate(entries):
            item = _object(entry, f"lanes[{index}]")
            if set(item) - {"lane", "report", "metadata"}:
                raise ReviewValidationError(f"unknown lanes[{index}] key")
            if "lane" not in item or "report" not in item:
                raise ReviewValidationError(f"lanes[{index}] requires lane and report")
            lane = _string(item["lane"], f"lanes[{index}].lane")
            if lane in result:
                raise ReviewValidationError(f"duplicate lane: {lane}")
            result[lane] = item
        return result
    if not isinstance(entries, dict):
        raise ReviewValidationError("group lanes must be an object or list")
    for lane, entry in entries.items():
        if not isinstance(lane, str):
            raise ReviewValidationError("group lane names must be strings")
        if lane in result:
            raise ReviewValidationError(f"duplicate lane: {lane}")
        if isinstance(entry, dict) and "report" in entry:
            if set(entry) - {"report", "metadata"}:
                raise ReviewValidationError(f"unknown {lane} lane input key")
            result[lane] = entry
        else:
            result[lane] = {"report": entry}
    return result


def validate_group(
    group: str | bytes | Path | Mapping[str, Any] | Sequence[Any],
    *,
    task_id: str | None = None,
    revision: int | None = None,
    round: int | None = None,
    mode: str | None = None,
    route: str | None = None,
) -> dict[str, Any]:
    """Validate the available lane reports and compute a deterministic acceptance object."""

    raw = load_json(group)
    container = raw if isinstance(raw, dict) else {}
    lane_inputs = _group_inputs(raw)
    for field, expected in (
        ("task_id", task_id),
        ("revision", revision),
        ("round", round),
        ("mode", mode),
        ("route", route),
    ):
        if expected is not None and field in container:
            actual = container[field]
            if field == "route":
                actual = ROUTE_ALIASES.get(actual, actual) if isinstance(actual, str) else actual
                expected = ROUTE_ALIASES.get(expected, expected) if isinstance(expected, str) else expected
            if actual != expected:
                raise ReviewValidationError(f"group.{field} does not match expected value")
    task_id_value = task_id if task_id is not None else container.get("task_id")
    revision_value = revision if revision is not None else container.get("revision")
    round_value = round if round is not None else container.get("round")
    mode_value = mode if mode is not None else container.get("mode")
    route_value = route if route is not None else container.get("route")
    task_id_value = _identifier(task_id_value, "task_id")
    revision_value = _positive_integer(revision_value, "revision")
    round_value = _positive_integer(round_value, "round")
    mode_value = _string(mode_value, "mode")
    route_value = _normalize_route(route_value)
    if mode_value not in MODES:
        raise ReviewValidationError(f"mode must be one of {', '.join(MODES)}")
    if route_value not in ROUTES:
        raise ReviewValidationError(f"route must be one of {', '.join(ROUTES)}")

    required = _required_lanes(mode_value, route_value)
    valid_reports: dict[str, dict[str, Any]] = {}
    invalid_lanes: set[str] = set()
    for lane, entry in lane_inputs.items():
        if lane not in LANES:
            invalid_lanes.add(lane)
            continue
        if not isinstance(entry, dict) or "report" not in entry:
            invalid_lanes.add(lane)
            continue
        try:
            report = validate_report(
                entry["report"],
                task_id=task_id_value,
                revision=revision_value,
                expected_round=round_value,
                mode=mode_value,
                lane=lane,
            )
            if lane != "sol":
                if "metadata" not in entry:
                    raise ReviewValidationError(f"{lane} lane requires transport metadata")
                validate_transport_metadata(entry["metadata"], lane=lane, route=route_value)
        except ReviewValidationError:
            invalid_lanes.add(lane)
            continue
        valid_reports[lane] = report

    route_is_valid = (
        (mode_value == "simple" and route_value == "native")
        or (mode_value in {"premortem", "ordinary", "strong"} and route_value in {"opencode", "direct"})
    )
    complete = route_is_valid and not invalid_lanes and all(
        lane in valid_reports for lane in required
    )
    accepted_reports = [valid_reports[lane] for lane in required if lane in valid_reports]
    finding_refs = [
        {"lane": report["lane"], "id": finding["id"]}
        for report in accepted_reports
        for finding in report["findings"]
    ]
    degraded = mode_value == "strong" and route_value in {"direct", "none"}
    return {
        "schema": ACCEPTANCE_SCHEMA,
        "kind": "pre_mortem" if mode_value == "premortem" else "code_review",
        "task_id": task_id_value,
        "revision": revision_value,
        "round": round_value,
        "mode": mode_value,
        "route": route_value,
        "required_lanes": list(required),
        "accepted_lanes": [lane for lane in required if lane in valid_reports],
        "degraded": degraded,
        "complete": complete,
        "verdict": _group_verdict(mode_value, accepted_reports, complete),
        "finding_refs": finding_refs,
    }


def validate_report_group(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Compatibility alias for group validation."""

    return validate_group(*args, **kwargs)


def _parse_lane_path(values: Sequence[str], field: str) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for item in values:
        if "=" not in item:
            raise ReviewValidationError(f"{field} entries must use lane=path")
        lane, path = item.split("=", 1)
        if lane in result:
            raise ReviewValidationError(f"duplicate {field} lane: {lane}")
        if not path:
            raise ReviewValidationError(f"{field} path must not be empty")
        result[lane] = Path(path)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    report = subparsers.add_parser("report", help="validate one lane report")
    report.add_argument("path", nargs="?", help="report JSON path")
    report.add_argument("--input", "--report", dest="input_path")
    report.add_argument("--task-id")
    report.add_argument("--revision", type=int)
    report.add_argument("--round", dest="round_number", type=int)
    report.add_argument("--mode", "--review-mode", dest="mode")
    report.add_argument("--lane")
    report.add_argument("--kind")
    report.add_argument("--metadata")
    report.add_argument("--route")
    report.add_argument("--expected-model")

    group = subparsers.add_parser("group", help="validate a lane group")
    group.add_argument("path", nargs="?", help="group manifest JSON path")
    group.add_argument("--input", dest="input_path")
    group.add_argument("--task-id")
    group.add_argument("--revision", type=int)
    group.add_argument("--round", dest="round_number", type=int)
    group.add_argument("--mode")
    group.add_argument("--route")
    group.add_argument("--report", action="append", default=[])
    group.add_argument("--metadata", action="append", default=[])
    group.add_argument("--gate", action="store_true", help="return exit two for a rejected decision")
    return parser


def _report_command(args: argparse.Namespace) -> dict[str, Any]:
    path = args.input_path or args.path
    if not path:
        raise ReviewValidationError("report requires a JSON path")
    result = validate_report(
        Path(path),
        task_id=args.task_id,
        revision=args.revision,
        expected_round=args.round_number,
        mode=args.mode,
        lane=args.lane,
        kind=args.kind,
    )
    if args.metadata:
        validate_transport_metadata(
            Path(args.metadata),
            lane=args.lane,
            route=args.route,
            expected_model=args.expected_model,
        )
    return result


def _group_command(args: argparse.Namespace) -> dict[str, Any]:
    path = args.input_path or args.path
    if path:
        return validate_group(
            Path(path),
            task_id=args.task_id,
            revision=args.revision,
            round=args.round_number,
            mode=args.mode,
            route=args.route,
        )
    report_paths = _parse_lane_path(args.report, "report")
    metadata_paths = _parse_lane_path(args.metadata, "metadata")
    lanes = {
        lane: {"report": report_path, "metadata": metadata_paths.get(lane)}
        for lane, report_path in report_paths.items()
    }
    return validate_group(
        {
            "task_id": args.task_id,
            "revision": args.revision,
            "round": args.round_number,
            "mode": args.mode,
            "route": args.route,
            "lanes": lanes,
        }
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    # Accept the equally useful ``--mode report|group`` spelling used by shell chains.
    for index in range(len(raw_args) - 1):
        if raw_args[index] in {"--mode", "--validator-mode"} and raw_args[index + 1] in {
            "report",
            "group",
        }:
            command = raw_args[index + 1]
            raw_args = [command, *raw_args[:index], *raw_args[index + 2 :]]
            break
    args = parser.parse_args(raw_args)
    try:
        result = _report_command(args) if args.command == "report" else _group_command(args)
    except (ReviewValidationError, OSError, TypeError, ValueError) as exc:
        print(f"review-validator: {exc}", file=sys.stderr)
        return EXIT_VALIDATION_ERROR
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    if args.command == "group" and args.gate and result["verdict"] not in GATE_ACCEPTED_VERDICTS:
        return EXIT_GATE_REJECTION
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
