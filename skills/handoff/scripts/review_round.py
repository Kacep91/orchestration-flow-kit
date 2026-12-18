#!/usr/bin/env python3
"""Bind a review round to an exact revision and packet, and record its receipt.

  freeze  pin the reviewed revision of the target (optionally an isolated copy,
          with --deliver naming the work tree that will be handed over);
  packet  pin the packet and reviewer inputs all lanes receive (before dispatch);
  verify  confirm the reviewed revision, the delivered tree, the packet file
          and its pinned inputs are unchanged;
  record  validate the lane results and write review-rN/group-result.json in the
          session-metrics format; it verifies first and refuses on any change;
  scaffold print the standard packet header for a frozen round (to stdout);
  stats   read-only review metrics over task cards (runner runs, rounds, times).

Round limit: freezing round 5 or later needs --owner-continue with the owner's
basis.  Repair: when the previous round was recorded needs_changes, the packet
must carry a "## Закрытие замечаний" section (that exact heading outside code
fences and HTML comments, up to the next level-1 or level-2 ATX or Setext
heading; comment text does not count) naming every finding as LANE#INDEX
(1-based, from the result files listed in that round's receipt).
A disputed closure entry (`LANE#INDEX: оспорено → evidence`) requires an
accepted result with evidence from the original lane, or a later evidenced
repair on a changed revision. An incomplete round does not close a dispute.
stats counts each Opus run once per invocation_id over the window.
stats --flow adds first acceptance from the card-linked BB request, adjacent
receipt transitions, and gaps between root turns from the local metrics.json.
Optional review-rN/flow-timing.json must match the receipt's packet_sha256 and
give observed UTC timestamps checks_finished_at, prepass_finished_at and
canonical_started_at. The tail is prepass time after checks, not dispatch delay.

Revision identity (content, not location):
  git      HEAD + scope + diff against HEAD including untracked files;
  files    manifest of file hashes under --paths (non-Git targets);
  remote   --head and --diff-file from the remote Git wrapper; packet, verify and
           record need both produced again from the remote tree.

Lane ids are fixed: opus (external Claude, runner metadata required), astra,
sol (native).  Stdlib only; the script never changes the target, the index
or Git state.  The receipt checks mirror the session-metrics reader (host.ts);
test_review_round.PluginContract runs the real reader to catch drift.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATUSES = ("accepted", "needs_changes", "incomplete")
LANES = {"opus": "external", "astra": "native", "sol": "native"}
THREAD_RE = re.compile(r"thr_[a-z0-9]+\Z")
BASENAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
HEAD_RE = re.compile(r"[0-9a-f]{40}\Z|[0-9a-f]{64}\Z")
SHA_RE = re.compile(r"[a-f0-9]{64}\Z")
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})\Z")
RUN_ID_RE = re.compile(r"\d{8}-[a-z0-9][a-z0-9-]*-[a-f0-9]{8}\Z")
SKIP_DIRS = {".git", "__pycache__", "node_modules"}
TASK_STORAGE = Path.home() / ".pi" / "task-storage"
INPUTS = Path("scratch/inputs")
REVIEW_METHOD = ("code-reviewer/SKILL.md", "code-reviewer/references/quality-lens.md")
METHOD_BASELINE = REVIEW_METHOD + ("handoff/SKILL.md", "claude-review/SKILL.md",
                                   "writing-plans/references/plan-review.md")

# Runner failure categories meaning the lane could not run at all.  A timeout is
# not included: the runner does not record confirmed process-group cleanup.
MAX_AUTO_ROUNDS = 4
FILL_MARKER = "<!-- fill -->"
CLOSURE_TITLE = "Закрытие замечаний"
OWNER_DECISIONS_TITLE = "Решения владельца"
FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})")
FINDING_REF = r"(?:opus|astra|sol)#[1-9][0-9]*"
FORMATTED_REF = rf"(?:{FINDING_REF}|`{FINDING_REF}`|\*\*{FINDING_REF}\*\*|__{FINDING_REF}__)"
CLOSURE_ROW_RE = re.compile(
    rf"[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(?P<refs>{FORMATTED_REF}"
    rf"(?:[ \t]*[,;+/][ \t]*{FORMATTED_REF})*)[ \t]*:[ \t]*(?P<detail>\S.*)")
DISPUTE_WORD_RE = re.compile(r"(?<![^\W_])оспорено(?![^\W_])", re.IGNORECASE)
QUOTED_DISPUTE_RE = re.compile(r'`оспорено`|«оспорено»|"оспорено"|“оспорено”', re.IGNORECASE)
DISPUTE_ROW_RE = re.compile(r"(?:оспорено|`оспорено`|\*\*оспорено\*\*|__оспорено__)[ \t]*→[ \t]*\S.*",
                            re.IGNORECASE)
CLOSURE_FORMAT = ("use one line per disposition: LANE#INDEX: repair evidence or "
                  "LANE#INDEX: оспорено → evidence")
HEADING_RE = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*\Z")
SETEXT_RE = re.compile(r" {0,3}(?:=+|-+)[ \t]*\Z")
THEMATIC_RE = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*\Z")
# A quote or list item line; group 1 is the number of an ordered item.
CONTAINER_RE = re.compile(r" {0,3}(?:>|[-+*](?:[ \t]|\Z)|(\d{1,9})[.)](?:[ \t]|\Z))")
COMMENT_START_RE = re.compile(r" {0,3}<!--")
UNAVAILABLE_CATEGORIES = {"authentication", "rate_limit", "model_unavailable", "service_unavailable"}
# Mirrors of the session-metrics reader (host.ts).
CLAUDE_MODEL, CLAUDE_EFFORT = "claude-opus-5-5", "medium"
MAX_RESULT_BYTES, MAX_METADATA_BYTES, MAX_RECEIPT_BYTES = 1024 * 1024, 256 * 1024, 256 * 1024
MAX_CARD_BYTES, MAX_TASK_CHILDREN, MAX_REVIEW_DIRS = 256 * 1024, 2048, 1000
TIMING_KEYS = ("process_started_at", "process_ended_at", "process_elapsed_ms")
RUNNER_FAILURE_STATUSES = {
    "claude_not_found", "spawn_error", "stream_too_large", "event_too_large", "duplicate_result", "stdin_io_error",
    "timeout", "stream_io_error", "nonzero_exit", "missing_result", "invalid_json", "terminal_error",
    "permission_denials", "empty_result", "invalid_review_schema", "conflicting_findings", "invalid_image_entry",
    "invalid_image_file", "image_too_large", "unsupported_image_type", "image_hash_mismatch", "invalid_image_packet",
    "image_request_too_large", "publication_or_io_error",
}


class UsageError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def round_dir(task_dir: Path, number: int) -> Path:
    if number < 1:
        raise UsageError("round must be >= 1")
    return task_dir / f"review-r{number}"


def write_new(path: Path, data: bytes, *, mode: int = 0o600, dir_fd: int | None = None) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=dir_fd)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def read_json(path: Path, limit: int | None = None) -> dict:
    if limit is not None and path.stat().st_size > limit:
        raise UsageError(f"{path.name} exceeds {limit} bytes")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise UsageError(f"{path.name} is not a JSON object")
    return value


# ---------------------------------------------------------------- revision

def git_top(target: Path) -> Path | None:
    probe = subprocess.run(["git", "-C", str(target), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
    return Path(probe.stdout.strip()).resolve() if probe.returncode == 0 else None


def git_snapshot(top: Path, paths: list[str]) -> tuple[str, bytes, list[str]]:
    spec = ["--", *paths] if paths else []
    head = subprocess.run(["git", "-C", str(top), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    tracked = subprocess.run(["git", "-C", str(top), "diff", "--binary", "HEAD", *spec],
                             capture_output=True, check=True).stdout
    listed = subprocess.run(["git", "-C", str(top), "ls-files", "--others", "--exclude-standard", "-z", *spec],
                            capture_output=True, check=True).stdout.split(b"\0")
    parts, names = [tracked], []
    for raw in sorted(name for name in listed if name):
        name = raw.decode()
        names.append(name)
        added = subprocess.run(["git", "-C", str(top), "diff", "--no-index", "--binary", "--", "/dev/null", name],
                               capture_output=True)
        if added.returncode not in (0, 1):  # 1 means "files differ", the expected case
            raise UsageError(f"cannot diff untracked file {name}: {added.stderr.decode(errors='replace').strip()}")
        parts.append(added.stdout)
    return head, b"".join(parts), names


def file_manifest(target: Path, paths: list[str]) -> dict[str, str]:
    if not paths:
        raise UsageError("a non-Git target needs --paths")
    manifest: dict[str, str] = {}
    for rel in paths:
        start = (target / rel).resolve()
        if not start.is_relative_to(target):
            raise UsageError(f"path escapes target: {rel}")
        if not start.exists():
            manifest[str(start.relative_to(target))] = "missing"
            continue
        files = [start] if start.is_file() else sorted(
            p for p in start.rglob("*") if p.is_file() and not SKIP_DIRS.intersection(p.relative_to(target).parts))
        for file in files:
            manifest[str(file.relative_to(target))] = sha256_bytes(file.read_bytes())
    return dict(sorted(manifest.items()))


def snapshot(mode: str, target: Path, paths: list[str], head: str | None, diff_file: str | None) -> dict:
    """Content identity of target in the given mode; location is not part of it."""
    if mode == "remote":
        if not head or not diff_file:
            raise UsageError("remote mode needs a fresh --head and --diff-file from the remote wrapper")
        if not HEAD_RE.fullmatch(head):
            raise UsageError("--head must be a full Git object id")
        diff = Path(diff_file).read_bytes()
        return {"identity": {"mode": mode, "paths": paths, "head": head, "diff_sha256": sha256_bytes(diff)},
                "diff": diff}
    if head or diff_file:
        raise UsageError("--head/--diff-file are only for remote mode")
    if mode == "git":
        top = git_top(target)
        if top is None:
            raise UsageError(f"not a Git work tree: {target}")
        git_head, diff, untracked = git_snapshot(top, paths)
        return {"identity": {"mode": mode, "paths": paths, "head": git_head, "diff_sha256": sha256_bytes(diff)},
                "diff": diff, "untracked": untracked}
    return {"identity": {"mode": mode, "paths": paths, "manifest": file_manifest(target, paths)}, "diff": None}


def cmd_freeze(args: argparse.Namespace) -> int:
    target = Path(args.target).resolve()
    if not target.is_dir():
        raise UsageError(f"target is not a directory: {target}")
    out = round_dir(Path(args.task_dir).resolve(), args.round)
    if (out / "revision.json").exists():
        raise UsageError(f"{out}/revision.json already exists; rounds are immutable, use the next round")
    owner_continue = (args.owner_continue or "").strip()
    if args.round > MAX_AUTO_ROUNDS and not owner_continue:
        raise UsageError(f"round {args.round} exceeds the limit of {MAX_AUTO_ROUNDS} review rounds: "
                         "pass --owner-continue with the owner's decision to continue")
    if args.diff_file or args.head:
        mode = "remote"
        if args.deliver:
            raise UsageError("--deliver is not supported in remote mode")
    elif (top := git_top(target)) is not None:
        mode, target = "git", top
    else:
        mode = "files"
    deliver = None
    if args.deliver:
        deliver = Path(args.deliver).resolve()
        if mode == "git":
            deliver = git_top(deliver) or deliver
        if deliver == target:
            raise UsageError("--deliver must differ from the reviewed copy")
    paths = args.paths or []
    state = snapshot(mode, target, paths, args.head, args.diff_file)
    revision = sha256_bytes(canonical(state["identity"]))
    if deliver is not None:
        delivered = sha256_bytes(canonical(snapshot(mode, deliver, paths, None, None)["identity"]))
        if delivered != revision:
            raise UsageError("the work tree to deliver differs from the reviewed copy at freeze")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state["diff"] is not None:
        write_new(out / "revision.diff", state["diff"])
    record = {"schema_version": 3, "round": args.round, "target": str(target),
              "deliver": str(deliver) if deliver else None, **state["identity"], "revision_sha256": revision,
              "frozen_at": now_iso()}
    if owner_continue:
        record["owner_continue"] = owner_continue
    write_new(out / "revision.json", (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps({"round": args.round, "revision_sha256": revision,
                      "diff": str(out / "revision.diff") if state["diff"] is not None else None,
                      "untracked": state.get("untracked", [])}, ensure_ascii=False))
    return 0


def latest_round(task_dir: Path) -> int:
    numbers = [int(m.group(1)) for p in task_dir.glob("review-r*/revision.json")
               if (m := re.fullmatch(r"review-r(\d+)", p.parent.name))]
    if not numbers:
        raise UsageError(f"no frozen round under {task_dir}")
    return max(numbers)


def changed_keys(frozen: dict, current: dict) -> list[str]:
    if frozen["mode"] == "files":
        old, new = frozen["manifest"], current["manifest"]
        return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    return ["HEAD"] if frozen.get("head") != current.get("head") else ["diff"]


def packet_state(folder: Path) -> dict | None:
    """None when no packet is pinned; otherwise whether the pinned file is intact."""
    if not (folder / "packet.json").is_file():
        return None
    pinned = read_json(folder / "packet.json")
    path = Path(pinned["file"])
    current = sha256_bytes(path.read_bytes()) if path.is_file() else None
    return {"pinned": pinned, "unchanged": current == pinned["packet_sha256"]}


def compare(task_dir: Path, number: int, head: str | None, diff_file: str | None) -> dict:
    folder = round_dir(task_dir, number)
    frozen = read_json(folder / "revision.json")
    mode, paths = frozen["mode"], frozen["paths"]
    current = snapshot(mode, Path(frozen["target"]), paths, head, diff_file)["identity"]
    revision = sha256_bytes(canonical(current))
    report = {"round": number, "frozen": frozen["revision_sha256"], "current": revision,
              "revision_unchanged": revision == frozen["revision_sha256"]}
    if not report["revision_unchanged"]:
        report["changed"] = changed_keys(frozen, current)
    unchanged = report["revision_unchanged"]
    if frozen.get("deliver"):
        delivered = snapshot(mode, Path(frozen["deliver"]), paths, None, None)["identity"]
        report["deliver_matches"] = sha256_bytes(canonical(delivered)) == frozen["revision_sha256"]
        if not report["deliver_matches"]:
            report["deliver_changed"] = changed_keys(frozen, delivered)
        unchanged = unchanged and report["deliver_matches"]
    packet = packet_state(folder)
    if packet is not None:
        report["packet_unchanged"] = packet["unchanged"]
        unchanged = unchanged and packet["unchanged"]
        pinned = packet["pinned"]
        if pinned.get("schema_version") != 1 or "inputs" in pinned:
            report["inputs_unchanged"] = (pinned.get("schema_version") == 2
                                          and pinned.get("round") == number
                                          and pinned.get("revision_sha256") == report["frozen"]
                                          and inputs_match(folder, frozen, pinned.get("inputs")))
            unchanged = unchanged and report["inputs_unchanged"]
    elif os.path.lexists(folder / INPUTS):
        report["inputs_unchanged"] = unchanged = False
    report["unchanged"] = unchanged
    return report


def cmd_verify(args: argparse.Namespace) -> int:
    task_dir = Path(args.task_dir).resolve()
    report = compare(task_dir, args.round or latest_round(task_dir), args.head, args.diff_file)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["unchanged"] else 3


# ------------------------------------------------------------------ packet

@contextmanager
def input_directory(path: Path, *, dir_fd: int | None = None, create: bool = False):
    if ".." in path.parts:
        raise UsageError(f"parent traversal is not allowed in input paths: {path}")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor or ".", flags, dir_fd=dir_fd)
    try:
        for part in path.parts[1:] if path.is_absolute() else path.parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_input(path: Path, *, readonly: bool = False, dir_fd: int | None = None) -> bytes:
    with input_directory(path.parent, dir_fd=dir_fd) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as handle:
            mode = os.fstat(handle.fileno()).st_mode
            if not stat.S_ISREG(mode) or (readonly and stat.S_IMODE(mode) != 0o400):
                raise UsageError(f"invalid reviewer input: {path}")
            return handle.read()


def revision_input(frozen: dict) -> str:
    return "manifest.json" if frozen["mode"] == "files" else "revision.diff"


def includes_method(frozen: dict, revision: bytes, skills: Path) -> bool:
    paths = {*METHOD_BASELINE, *(f"skills/{rel}" for rel in METHOD_BASELINE)}
    for root in (frozen["target"], frozen.get("deliver")):
        if root is not None:
            base = Path(root)
            paths.update(path.relative_to(base).as_posix() for rel in METHOD_BASELINE
                         if (path := skills / rel).is_relative_to(base))
    if frozen["mode"] == "files":
        return not paths.isdisjoint(frozen["manifest"])
    names = b"|".join(re.escape(rel.encode()) for rel in sorted(paths))
    ordinary = rb"^diff --git (?:a/)?(" + names + rb") (?:b/)?\1$"
    moved = rb"^(?:rename|copy) (?:from|to) (?:" + names + rb")$"
    if re.search(ordinary + b"|" + moved, revision, re.M):
        return True
    if frozen["mode"] != "git":
        return False
    config = subprocess.run(["git", "-C", frozen["target"], "config", "--null", "--get-regexp",
                             r"^diff\.(srcprefix|dstprefix)$"], capture_output=True)
    if config.returncode != 1:
        config.check_returncode()
    configured = dict(entry.split(b"\n", 1) for entry in config.stdout.split(b"\0") if entry)
    prefixes = [(b"c/", b"w/"), (b"1/", b"2/")]
    if configured:
        prefixes.append((configured.get(b"diff.srcprefix", b"a/"), configured.get(b"diff.dstprefix", b"b/")))
    return any(re.search(rb"^diff --git " + re.escape(src) + rb"(" + names + rb") " + re.escape(dst) + rb"\1$",
                         revision, re.M) for src, dst in prefixes)


def collect_inputs(folder: Path, frozen: dict, baseline: str | None) -> dict[str, bytes]:
    name = revision_input(frozen)
    keys = ("manifest",) if name == "manifest.json" else ("head", "diff_sha256")
    identity = {key: frozen[key] for key in ("mode", "paths", *keys)}
    if sha256_bytes(canonical(identity)) != frozen["revision_sha256"]:
        raise UsageError("revision.json does not match the frozen revision hash")
    if name == "manifest.json":
        revision = (json.dumps(frozen["manifest"], ensure_ascii=False, indent=2) + "\n").encode()
    else:
        revision = read_input(folder / name)
        if sha256_bytes(revision) != frozen["diff_sha256"]:
            raise UsageError("revision.diff does not match the frozen diff hash")
    skills = Path(__file__).resolve().parents[2]
    if baseline is None and includes_method(frozen, revision, skills):
        raise UsageError("the revision includes governing method files; pass --method-baseline")
    root = Path(baseline).absolute() if baseline is not None else skills
    method = METHOD_BASELINE if baseline is not None else REVIEW_METHOD
    return {name: revision, **{rel: read_input(root / rel) for rel in method}}


def inputs_match(folder: Path, frozen: dict, hashes: object) -> bool:
    name = revision_input(frozen)
    if not isinstance(hashes, dict) or set(hashes) not in ({name, *REVIEW_METHOD}, {name, *METHOD_BASELINE}):
        return False
    children: dict[Path, set[str]] = {}
    for rel in hashes:
        path = Path(rel)
        for entry in (path, *path.parents):
            if entry.name:
                children.setdefault(entry.parent, set()).add(entry.name)
    try:
        with input_directory(folder / INPUTS) as root:
            for parent, names in children.items():
                with input_directory(parent, dir_fd=root) as directory:
                    if set(os.listdir(directory)) != names:
                        return False
            return all(sha256_bytes(read_input(Path(rel), readonly=True, dir_fd=root)) == digest
                       for rel, digest in hashes.items())
    except (OSError, UsageError):
        return False


def cmd_packet(args: argparse.Namespace) -> int:
    task_dir = Path(args.task_dir).resolve()
    folder = round_dir(task_dir, args.round)
    if not (folder / "revision.json").is_file():
        raise UsageError(f"run freeze for round {args.round} first")
    if os.path.lexists(folder / "packet.json"):
        raise UsageError(f"{folder}/packet.json already exists; a changed packet needs a new round")
    if os.path.lexists(folder / INPUTS):
        raise UsageError(f"{folder / INPUTS} already exists; use a new round")
    report = compare(task_dir, args.round, args.head, args.diff_file)
    if not report["unchanged"]:
        raise UsageError("the reviewed revision or the delivered tree changed after freeze; freeze a new round")
    packet = Path(args.file).resolve()
    data = packet.read_bytes()  # one read: the checked bytes are the pinned bytes
    check_packet_text(data.decode(errors="replace"), task_dir, args.round)
    frozen = read_json(folder / "revision.json")
    if frozen["revision_sha256"] != report["frozen"]:
        raise UsageError("revision.json changed while preparing the packet")
    materials = collect_inputs(folder, frozen, args.method_baseline)
    pinned = {"schema_version": 2, "round": args.round, "file": str(packet),
              "packet_sha256": sha256_bytes(data), "revision_sha256": report["frozen"],
              "inputs": {name: sha256_bytes(content) for name, content in materials.items()},
              "pinned_at": now_iso()}
    with input_directory(folder) as round_fd:
        with input_directory(INPUTS.parent, dir_fd=round_fd, create=True) as scratch_fd:
            os.mkdir(INPUTS.name, mode=0o700, dir_fd=scratch_fd)
            with input_directory(Path(INPUTS.name), dir_fd=scratch_fd) as inputs_fd:
                for name, content in materials.items():
                    path = Path(name)
                    with input_directory(path.parent, dir_fd=inputs_fd, create=True) as parent_fd:
                        write_new(Path(path.name), content, mode=0o400, dir_fd=parent_fd)
        write_new(Path("packet.json"), (json.dumps(pinned, ensure_ascii=False, indent=2) + "\n").encode(),
                  dir_fd=round_fd)
    print(json.dumps({"round": args.round, "packet_sha256": pinned["packet_sha256"]}))
    return 0


def open_findings(task_dir: Path, number: int) -> list[str] | None:
    """LANE#INDEX of every finding of round N-1 when it was recorded needs_changes, else None.

    Only lanes listed in that round's receipt count, and each result file must
    still match the hash the receipt recorded.
    """
    if number < 2:
        return None
    folder = round_dir(task_dir, number - 1)
    receipt_path = folder / "group-result.json"
    if not receipt_path.is_file():
        return None
    receipt = read_json(receipt_path)
    if receipt.get("status") != "needs_changes":
        return None
    ids: list[str] = []
    for lane in receipt.get("lanes", []):
        name = lane.get("result_file")
        if not name:
            continue
        path = folder / Path(name).name
        data = path.read_bytes() if path.is_file() else None  # one read: hash and parse the same bytes
        if data is None or sha256_bytes(data) != lane.get("result_sha256"):
            raise UsageError(f"round {number - 1}: {name} does not match the hash in its receipt")
        result = json.loads(data)
        findings = result.get("findings") if isinstance(result, dict) else None
        if not isinstance(findings, list):
            raise UsageError(f"round {number - 1}: {name} has no findings list")
        ids.extend(f"{lane['id']}#{index}" for index in range(1, len(findings) + 1))
    return ids


def strip_comments(line: str, in_comment: bool) -> tuple[str, bool]:
    """The line without HTML comment text, and whether a comment is still open after it."""
    visible: list[str] = []
    while True:
        if in_comment:
            end = line.find("-->")
            if end < 0:
                return "".join(visible), True
            line, in_comment = line[end + 3:], False
        start = line.find("<!--")
        if start < 0:
            return "".join(visible) + line, False
        visible.append(line[:start])
        line, in_comment = line[start + 4:], True


def heading_section(text: str, title: str, *, verbatim: bool = False) -> str | None:
    """Body of the exact level-2 heading, up to the next level-1 or level-2 heading.

    Do not auto-copy owner decisions from a card containing fence markers.
    """
    if verbatim and ("```" in text or "~~~" in text):
        return None
    fence: tuple[str, int] | None = None  # marker character and length of the open fence
    comment = False  # an HTML comment is still open from an earlier line
    in_paragraph = False
    title_start: int | None = None  # body index of the paragraph a Setext underline would make a title
    body: list[str] | None = None
    join = "".join if verbatim else "\n".join
    for raw in text.splitlines(keepends=verbatim):
        line = raw.rstrip("\r\n") if verbatim else raw
        if fence is not None:
            marker = FENCE_RE.match(line)
            if (marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= fence[1]
                    and not line[marker.end():].strip()):
                fence = None
            continue
        if verbatim and "<!--" in line:
            return None
        raw_html = comment or COMMENT_START_RE.match(line)  # a comment block line has no Markdown structure
        line, comment = strip_comments(line, comment)
        marker = FENCE_RE.match(line)
        if raw_html or not line.strip():
            in_paragraph = False
        elif marker and not (marker.group(1)[0] == "`" and "`" in line[marker.end():]):
            fence = (marker.group(1)[0], len(marker.group(1)))
            in_paragraph = False
            continue
        elif heading := HEADING_RE.match(line):
            in_paragraph = False
            level = len(heading.group(1))
            if body is not None and level <= 2:
                return join(body)
            if body is None and level == 2 and heading.group(2) == title:
                body = []
                continue
        elif in_paragraph and SETEXT_RE.match(line):
            if body is not None and title_start is not None:
                return join(body[:title_start])
            in_paragraph = False  # under a list item or quote: a horizontal rule or lazy text
        elif THEMATIC_RE.match(line):
            in_paragraph = False
        else:
            # A quote, a bullet or an item numbered 1 interrupts a paragraph; a Setext underline
            # cannot sit under such a container's paragraph.
            container = CONTAINER_RE.match(line)
            if not in_paragraph or (container and container.group(1) in (None, "1")):
                in_paragraph = True
                title_start = None if container else len(body or ())
        if body is not None:
            body.append(raw if verbatim else line)
    return join(body) if body is not None else None


def closure_dispositions(text: str, required: list[str] | set[str]) -> tuple[set[str], dict[str, str]]:
    section = heading_section(text, CLOSURE_TITLE)
    if section is None and required:
        raise UsageError(f"missing '## {CLOSURE_TITLE}' covering {', '.join(sorted(required))}; {CLOSURE_FORMAT}")
    disputed, repairs = set(), {}
    for line in (section or "").splitlines():
        row = CLOSURE_ROW_RE.fullmatch(line)
        is_dispute = row is not None and DISPUTE_ROW_RE.fullmatch(row["detail"])
        if not is_dispute and DISPUTE_WORD_RE.search(line):
            repair_fields = row["detail"].split("→") if row is not None else []
            if len(repair_fields) == 4:
                repair_fields[-1] = QUOTED_DISPUTE_RE.sub("", repair_fields[-1])
            if len(repair_fields) != 4 or any(not field.strip() or DISPUTE_WORD_RE.search(field)
                                              for field in repair_fields):
                raise UsageError(f"ambiguous dispute in '## {CLOSURE_TITLE}'; {CLOSURE_FORMAT}")
        if row is None:
            continue
        for finding in re.findall(FINDING_REF, row["refs"]):
            if finding in disputed or finding in repairs:
                raise UsageError(f"duplicate disposition for {finding}; {CLOSURE_FORMAT}")
            if is_dispute:
                disputed.add(finding)
            else:
                repairs[finding] = row["detail"]
    missing = set(required) - disputed - repairs.keys()
    if missing:
        raise UsageError(f"missing disposition for {', '.join(sorted(missing))}; {CLOSURE_FORMAT}")
    return disputed, repairs


def check_packet_text(text: str, task_dir: Path, number: int) -> None:
    if FILL_MARKER in text:
        raise UsageError(f"the packet still has unfilled {FILL_MARKER} placeholders")
    closure_dispositions(text, open_findings(task_dir, number) or [])


# ---------------------------------------------------------------- scaffold

SCAFFOLD_SECTIONS = (
    "Original owner request (verbatim)",
    OWNER_DECISIONS_TITLE,
    "What changed and non-scope",
    "Callers, contracts and unchanged consumers",
    "Checks: command, observed result, real boundary, mock limits",
    "Authors and test authors: routes and write scopes",
    "Pre-existing bug: RED on the original, GREEN on the fix, or the gap",
    "Browser/runtime evidence or not applicable by scope",
    "Known gaps and residual risks",
)


def cmd_scaffold(args: argparse.Namespace) -> int:
    task_dir = Path(args.task_dir).resolve()
    folder = round_dir(task_dir, args.round)
    if not (folder / "revision.json").is_file():
        raise UsageError(f"run freeze for round {args.round} first")
    frozen = read_json(folder / "revision.json")
    inputs = folder / INPUTS
    lines = [f"# Review packet {task_dir.name} — round {args.round}", "",
             "## Governing context and exact revision", "",
             f"- Target: {frozen['target']} ({frozen['mode']})"]
    if frozen.get("head"):
        lines.append(f"- HEAD: {frozen['head']}")
    label = "Frozen manifest" if frozen["mode"] == "files" else "Frozen diff"
    lines.append(f"- {label}: {inputs / revision_input(frozen)} — review exactly these bytes")
    if frozen.get("paths"):
        lines.append(f"- Scope: {', '.join(frozen['paths'])}")
    if frozen.get("deliver"):
        lines.append(f"- Isolated copy; work tree to deliver: {frozen['deliver']}")
    if frozen.get("owner_continue"):
        lines.append(f"- Owner's decision to continue: {frozen['owner_continue']}")
    lines += ["- The original request and verbatim `## Решения владельца` are in this packet.",
              f"- Governing method: `{inputs / REVIEW_METHOD[0]}` and `{inputs / REVIEW_METHOD[1]}`. "
              "Use only pre-change method or route files explicitly named in this packet from the inputs directory, "
              "and the target's AGENTS.md within the review root. Do not follow references outside "
              "the reviewed root and the supplied inputs for governing context.",
              "- Read-only: no edits to reviewed files, pinned inputs, formatters, installs, deploys, delegation, "
              "private sessions or external calls",
              f"- Scratch only: {folder / 'scratch'}", ""]
    ids = open_findings(task_dir, args.round)
    if ids is not None:
        lines += ["In the closure section use one line per disposition; group IDs with commas before the colon.",
                  "- `LANE#INDEX: violated → fixed → where else checked → evidence`",
                  "- `LANE#INDEX: оспорено → evidence`", "", f"## {CLOSURE_TITLE}", ""]
        lines += [f"- {i}: {FILL_MARKER}" for i in ids] + [""]
    try:
        card = read_input(task_dir / "task.md").decode()
    except FileNotFoundError:
        card = ""
    decisions = heading_section(card, OWNER_DECISIONS_TITLE, verbatim=True)
    for title in SCAFFOLD_SECTIONS:
        if title == OWNER_DECISIONS_TITLE and decisions and decisions.strip():
            lines += [f"## {title}\n{decisions}", ""]
        else:
            lines += [f"## {title}", "", FILL_MARKER, ""]
    sys.stdout.write("\n".join(lines))
    return 0


# ------------------------------------------------------------------- stats

def parse_time(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def summary(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    p90 = ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]
    return {"n": len(ordered), "median": round(median, 1), "p90": round(p90, 1), "max": round(ordered[-1], 1)}


def safe_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def flow_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not ISO_RE.fullmatch(value) or value.endswith("-00:00"):
        return None
    return parse_time(value)


def flow_json(path: Path, limit: int) -> dict:
    try:
        return read_json(path, limit) if path.is_file() and not path.is_symlink() else {}
    except (OSError, ValueError, UsageError, RecursionError):
        return {}


def bound_file(folder: Path, name: object, digest: object, limit: int) -> bytes | None:
    if not isinstance(name, str) or name in (".", "..") or not BASENAME_RE.fullmatch(name):
        return None
    path = folder / name
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= limit:
            data = path.read_bytes()
            if sha256_bytes(data) == digest:
                return data
    except OSError:
        pass
    return None


def prepass_tail(folder: Path, receipt: dict, recorded: datetime | None) -> float | None:
    timing = flow_json(folder / "flow-timing.json", MAX_METADATA_BYTES)
    packet = receipt.get("packet_sha256")
    if (recorded is None or not isinstance(packet, str) or not SHA_RE.fullmatch(packet)
            or timing.get("packet_sha256") != packet):
        return None
    checks, prepass, canonical_start = (flow_time(timing.get(key)) for key in (
        "checks_finished_at", "prepass_finished_at", "canonical_started_at"))
    if (checks and prepass and canonical_start
            and all(t.utcoffset() == timedelta(0) for t in (checks, prepass, canonical_start))
            and max(checks, prepass) <= canonical_start <= recorded):
        return max(0.0, (prepass - checks).total_seconds())
    return None


def flow_packet(folder: Path, receipt: dict) -> bytes | None:
    pinned = flow_json(folder / "packet.json", MAX_METADATA_BYTES)
    name = pinned.get("file")
    if (not isinstance(name, str) or not name or type(pinned.get("round")) is not int
            or pinned["round"] != receipt["round"]
            or pinned.get("revision_sha256") != receipt["revision_sha256"]
            or pinned.get("packet_sha256") != receipt["packet_sha256"]):
        return None
    path = folder / name  # packet stores an absolute path; a local relative path is also unambiguous.
    if not path.is_relative_to(folder) or ".." in path.relative_to(folder).parts:
        return None
    try:
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > MAX_RESULT_BYTES:
            return None
        data = path.read_bytes()
    except (OSError, ValueError, RuntimeError):
        return None
    return data if sha256_bytes(data) == receipt["packet_sha256"] else None


def repair_evidence(previous: Path, current: Path, before: dict, after: dict) -> bool | None:
    packet = flow_packet(current, after)
    lanes = before.get("lanes")
    if packet is None or not isinstance(lanes, list):
        return None
    findings = []
    for lane in lanes:
        if not isinstance(lane, dict) or lane.get("id") not in tuple(LANES):
            return None
        if lane.get("status") != "needs_changes":
            continue
        data = bound_file(previous, lane.get("result_file"), lane.get("result_sha256"), MAX_RESULT_BYTES)
        try:
            result = json.loads(data) if data is not None else None
        except (ValueError, RecursionError):
            return None
        if (not isinstance(result, dict) or result.get("status") != "needs_changes"
                or not isinstance(result.get("findings"), list) or not result["findings"]):
            return None
        findings.extend(f"{lane['id']}#{i}" for i in range(1, len(result["findings"]) + 1))
    if not findings:
        return None
    try:
        _, repairs = closure_dispositions(packet.decode(errors="replace"), findings)
    except UsageError:
        return None
    return bool(set(findings) & repairs.keys())


def unavailable_round(folder: Path, receipt: dict) -> bool:
    lanes = receipt.get("lanes")
    packet = receipt.get("packet_sha256")
    if not isinstance(lanes, list) or not isinstance(packet, str) or not SHA_RE.fullmatch(packet):
        return False
    unavailable = False
    for lane in lanes:
        if not isinstance(lane, dict) or lane.get("packet_sha256") != packet:
            return False
        if lane.get("status") == "accepted":
            continue
        if lane.get("status") != "incomplete" or "result_file" in lane or "result_sha256" in lane:
            return False
        if lane.get("id") in ("astra", "sol"):
            basis = object_field(lane, "unavailable_basis")
            number = receipt.get("round")
            pinned = flow_json(folder / "packet.json", MAX_METADATA_BYTES)
            if (type(number) is not int or folder.name != f"review-r{number}"
                    or receipt.get("group_id") != f"r{number}" or pinned.get("packet_sha256") != packet):
                return False
            data = bound_file(folder, basis.get("file"), basis.get("sha256"), MAX_METADATA_BYTES)
            if not data or not data.strip():
                return False
        elif lane.get("id") == "opus":
            data = bound_file(folder, lane.get("metadata_file"), lane.get("metadata_sha256"), MAX_METADATA_BYTES)
            try:
                meta = json.loads(data) if data is not None else None
            except (ValueError, RecursionError):
                return False
            if (not isinstance(meta, dict) or meta.get("thread_id") != receipt.get("thread_id")
                    or meta.get("packet_sha256") != packet or meta.get("output_published") is not False
                    or not classified_unavailable(meta)):
                return False
        else:
            return False
        unavailable = True
    return unavailable


def object_field(source: dict, key: str) -> dict:
    value = source.get(key)
    return value if isinstance(value, dict) else {}


def flow_task_start(metrics: dict, session: dict, snapshot: dict, task: Path) -> datetime | None:
    # A thread can contain several tasks. Use the request that owns the first
    # scoped card declaration, not created_at or a later reuse of the card.
    locators, scopes = session.get("task_locators"), snapshot.get("task_locator_scopes")
    requests, turns = metrics.get("requests"), metrics.get("turns")
    if not all(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
               for rows in (locators, scopes, requests, turns)):
        return None
    ids = [loc.get("task_locator_id") for loc in locators if isinstance(loc.get("task_file"), str)
           and Path(loc["task_file"]).parts[-2:] == (task.name, "task.md")]
    if len(ids) != 1 or not isinstance(ids[0], str) or not ids[0]:
        return None
    scope_ids = [link.get("scope_turn_id") for link in scopes if link.get("task_locator_id") == ids[0]]
    declared = [(flow_time(turn.get("started_at")), turn) for turn in turns if turn.get("scope_turn_id") in scope_ids]
    if not declared or any(start is None for start, _ in declared):
        return None
    first_turn_at, first_turn = min(declared, key=lambda item: item[0])
    if sum(at == first_turn_at for at, _ in declared) != 1 or not first_turn.get("scope_turn_id"):
        return None
    linked = [request for request in requests if request.get("task_locator_id") == ids[0]
              and isinstance(request.get("scoped_turn_ids"), list)
              and first_turn["scope_turn_id"] in request["scoped_turn_ids"]]
    if len(linked) != 1:
        return None
    first = linked[0]
    requested, accepted = first.get("requested_seq"), first.get("accepted_seq")
    at = flow_time(first.get("started_at"))
    if (at and at <= first_turn_at and first.get("kind") in ("thread-start", "new-turn")
            and first.get("status") != "rejected" and type(requested) is int and type(accepted) is int
            and 0 <= requested <= accepted):
        return at
    return None


def flow_turns(metrics: dict, generated: datetime) -> list[tuple[datetime, datetime]]:
    turns = metrics.get("turns")
    if not isinstance(turns, list):
        return []
    intervals = []
    for turn in turns:
        if not isinstance(turn, dict):
            return []
        started, ended = flow_time(turn.get("started_at")), flow_time(turn.get("ended_at"))
        status = turn.get("status")
        if status == "active" and "ended_at" in turn and turn["ended_at"] is None:
            ended = generated  # observed open only through this snapshot
        elif status not in ("completed", "failed", "interrupted"):
            return []
        if started is None or ended is None or not started <= ended <= generated:
            return []
        intervals.append((started, ended))
    return sorted(intervals)


def between_turns(intervals: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> float | None:
    if not intervals or intervals[0][0] > start:
        return None
    # Complement of the turn union, clipped to the receipt window. Do not
    # extrapolate a leading/trailing gap without both bounding turns.
    covered_until = start
    gaps = 0.0
    for left, right in intervals:
        if left > covered_until:
            gaps += (min(left, end) - covered_until).total_seconds()
        covered_until = max(covered_until, right)
        if covered_until >= end:
            return gaps
    return None


def transition_kind(previous: Path, current: Path, before: dict, after: dict) -> str:
    if before["status"] == "accepted":
        return "scope_or_unknown"
    if before["status"] == "needs_changes":
        repaired = repair_evidence(previous, current, before, after)
        if repaired is None:
            return "unknown"
        return "repair" if repaired else "scope_or_unknown"
    revision, next_revision = before.get("revision_sha256"), after.get("revision_sha256")
    if isinstance(revision, str) and revision.strip() and isinstance(next_revision, str) and next_revision.strip():
        if revision != next_revision:
            return "scope_or_unknown"
        if unavailable_round(previous, before):
            return "retry_unavailable"
    return "unknown"


def valid_receipt_identity(receipt: dict, number: int) -> bool:
    # Match the group identity emitted by record; the directory is not evidence
    # for omitted fields in an otherwise parseable JSON file.
    thread_id = receipt.get("thread_id")
    return (type(receipt.get("schema_version")) is int and receipt["schema_version"] == 1
            and receipt.get("kind") == "pi-review-group"
            and type(receipt.get("round")) is int and receipt["round"] == number
            and receipt.get("group_id") == f"r{number}" and receipt.get("status") in STATUSES
            and isinstance(thread_id, str) and THREAD_RE.fullmatch(thread_id) is not None
            and all(isinstance(receipt.get(key), str) and SHA_RE.fullmatch(receipt[key])
                    for key in ("revision_sha256", "packet_sha256")))


def has_accepted_lane(folder: Path, receipt: dict) -> bool:
    lanes = receipt.get("lanes")
    if not isinstance(lanes, list) or not 1 <= len(lanes) <= 20:
        return False
    packet = receipt["packet_sha256"]
    for lane in lanes:
        if (not isinstance(lane, dict) or lane.get("id") not in tuple(LANES) or lane.get("status") != "accepted"
                or lane.get("packet_sha256") != packet):
            continue
        external = LANES[lane["id"]] == "external"
        if not external and ("metadata_file" in lane or "metadata_sha256" in lane):
            continue
        data = bound_file(folder, lane.get("result_file"), lane.get("result_sha256"), MAX_RESULT_BYTES)
        if data is None:
            continue
        try:
            result = json.loads(data)
            if (not isinstance(result, dict) or result.get("status") != "accepted" or result.get("findings") != []
                    or not all(isinstance(result.get(key), list) for key in ("evidence", "residual_risks"))):
                continue
            if external:
                meta_data = bound_file(folder, lane.get("metadata_file"), lane.get("metadata_sha256"), MAX_METADATA_BYTES)
                meta = json.loads(meta_data) if meta_data is not None else None
                if (not isinstance(meta, dict) or meta.get("status") != "success"
                        or meta.get("thread_id") != receipt["thread_id"] or meta.get("packet_sha256") != packet
                        or meta.get("output_sha256") != lane["result_sha256"]):
                    continue
                check_metadata(meta, lane["id"])
        except (ValueError, RecursionError, UsageError):
            continue
        return True
    return False


def flow_card(task: Path, numbered: list[tuple[int, Path]]) -> dict:
    metrics = flow_json(task / "metrics.json", 7 * 1024 * 1024)  # session-metrics detail limit
    projector = object_field(metrics, "projector_state")
    snapshot, session = (object_field(projector, key) for key in ("snapshot", "session"))
    thread = session.get("thread_id")
    generated = flow_time(snapshot.get("generated_at"))
    collected = flow_time(snapshot.get("collection_window_start"))
    history = (metrics.get("schema_version") == 2 and isinstance(thread, str) and THREAD_RE.fullmatch(thread)
               and thread == object_field(metrics, "summary").get("thread_id")
               and snapshot.get("history_complete") is True and snapshot.get("history_left_truncated") is False
               and collected is not None and generated is not None and collected <= generated)
    task_start = flow_task_start(metrics, session, snapshot, task) if history else None
    intervals = flow_turns(metrics, generated) if history else []
    rounds, transitions = [], []
    previous = None
    saw_accepted = False
    first_accept_seconds = None
    first_accepted_at = latest_recorded = None
    for number, folder in numbered:
        if folder.is_symlink() or folder.name != f"review-r{number}" or number < 1:
            continue
        path = folder / "group-result.json"
        receipt = flow_json(path, MAX_RECEIPT_BYTES)
        valid = valid_receipt_identity(receipt, number)
        status = receipt["status"] if valid else None
        recorded = flow_time(receipt.get("recorded_at")) if valid else None
        rounds.append({"round": number, "prepass_tail_seconds": prepass_tail(folder, receipt, recorded)})
        if not path.is_file() or path.is_symlink():
            continue
        receipt_thread = receipt.get("thread_id")
        if previous is not None:
            prev_number, prev_folder, prev_receipt, prev_time = previous
            if number == prev_number + 1:
                kind, elapsed, gaps = "unknown", None, None
                if prev_time and recorded and prev_time <= recorded and prev_receipt["thread_id"] == receipt_thread:
                    elapsed = (recorded - prev_time).total_seconds()
                    if history and receipt_thread == thread and collected <= prev_time <= recorded <= generated:
                        gaps = between_turns(intervals, prev_time, recorded)
                    kind = transition_kind(prev_folder, folder, prev_receipt, receipt)
                transitions.append({"from_round": prev_number, "to_round": number, "kind": kind,
                                    "elapsed_seconds": elapsed, "between_turns_seconds": gaps})
        expected = previous[0] + 1 if previous else 1
        if not saw_accepted and (number != expected or status not in STATUSES or recorded is None):
            task_start = None  # a missing or unreadable earlier receipt may have been the first acceptance
        if recorded and task_start and (recorded < task_start or (first_accepted_at and recorded < first_accepted_at)):
            task_start = first_accept_seconds = None
        if status == "accepted" and not saw_accepted:
            first_accepted_at = recorded
            if (task_start and recorded and receipt_thread == thread and collected <= task_start <= recorded <= generated
                    and (latest_recorded is None or latest_recorded <= recorded)
                    and has_accepted_lane(folder, receipt)):
                first_accept_seconds = (recorded - task_start).total_seconds()
            saw_accepted = True
        if recorded and (latest_recorded is None or recorded > latest_recorded):
            latest_recorded = recorded
        previous = (number, folder, receipt, recorded)
    return {"card": task.name, "first_accept_seconds": first_accept_seconds,
            "transitions": transitions, "rounds": rounds}


def result_beside(meta_path: Path) -> Path:
    """The runner writes <out>.meta.json beside <out>; a receipt may name another pairing."""
    receipt = safe_json(meta_path.parent / "group-result.json") or {}
    for lane in receipt.get("lanes", []):
        if lane.get("metadata_file") == meta_path.name and lane.get("result_file"):
            return meta_path.parent / Path(lane["result_file"]).name
    return meta_path.with_name(meta_path.name[:-len(".meta.json")])


def cmd_stats(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else TASK_STORAGE
    tasks = sorted(p for p in root.iterdir() if p.is_dir() and re.match(r"\d{8}-", p.name)
                   and (not args.since or p.name[:8] >= args.since)
                   and (not args.until or p.name[:8] <= args.until))
    # One entry per Opus run over the whole window: a metadata file copied into a
    # later round carries the same invocation_id and is the same run.  Legacy
    # metadata without an id counts once per file.
    opus_runs: dict[str, dict] = {}
    round_minutes, packet_minutes, task_minutes = [], [], []
    flow_cards = []
    rounds_per_task: dict[int, int] = {}
    over_limit = owner_basis = 0
    for task in tasks:
        # Every numbered round directory counts, frozen or not (older cards predate freeze).
        numbered = sorted((int(m.group(1)), d) for d in task.glob("review-r*")
                          if (m := re.fullmatch(r"review-r(\d+)", d.name)) and d.is_dir())
        if args.flow and not task.is_symlink() and (task / "task.md").is_file() and not (task / "task.md").is_symlink():
            flow_cards.append(flow_card(task, numbered))
        for _, folder in numbered:
            for meta_path in sorted(folder.glob("*.meta.json")):
                meta = safe_json(meta_path)
                if not meta or meta.get("model_requested") != CLAUDE_MODEL:
                    continue
                run_id = meta.get("invocation_id")
                key = run_id if isinstance(run_id, str) and run_id else f"file:{meta_path}"
                entry = opus_runs.setdefault(key, {"meta": meta, "result": None})
                # Any copy whose result is beside it supplies the quality evidence.
                if entry["result"] is None and meta.get("status") == "success":
                    result = safe_json(result_beside(meta_path))
                    if result and isinstance(result.get("findings"), list):
                        entry["result"] = result
        if not numbered:
            continue
        rounds_per_task[len(numbered)] = rounds_per_task.get(len(numbered), 0) + 1
        if len(numbered) > MAX_AUTO_ROUNDS:
            over_limit += 1
            owner_basis += any((safe_json(f / "revision.json") or {}).get("owner_continue")
                               for n, f in numbered if n > MAX_AUTO_ROUNDS)
        first_frozen = parse_time((safe_json(numbered[0][1] / "revision.json") or {}).get("frozen_at"))
        accepted_at = None
        for _, folder in numbered:
            frozen = parse_time((safe_json(folder / "revision.json") or {}).get("frozen_at"))
            pinned = parse_time((safe_json(folder / "packet.json") or {}).get("pinned_at"))
            receipt = safe_json(folder / "group-result.json") or {}
            recorded = parse_time(receipt.get("recorded_at"))
            if frozen and pinned and (frozen.tzinfo is None) == (pinned.tzinfo is None):
                packet_minutes.append((pinned - frozen).total_seconds() / 60)
            if frozen and recorded and (frozen.tzinfo is None) == (recorded.tzinfo is None):
                round_minutes.append((recorded - frozen).total_seconds() / 60)
            if receipt.get("status") == "accepted" and recorded:
                accepted_at = recorded
        if first_frozen and accepted_at and (first_frozen.tzinfo is None) == (accepted_at.tzinfo is None):
            task_minutes.append((accepted_at - first_frozen).total_seconds() / 60)
    runs: dict[str, int] = {}
    details: dict[str, int] = {}
    durations, findings = [], []
    verdicts_needs = verdicts_total = 0
    for entry in opus_runs.values():
        meta, result = entry["meta"], entry["result"]
        status = str(meta.get("status"))
        runs[status] = runs.get(status, 0) + 1
        if meta.get("failure_detail"):
            details[str(meta["failure_detail"])] = details.get(str(meta["failure_detail"]), 0) + 1
        if status == "success" and isinstance(meta.get("duration_seconds"), (int, float)):
            durations.append(float(meta["duration_seconds"]))
            if result is not None:
                verdicts_total += 1
                verdicts_needs += result.get("status") == "needs_changes"
                findings.append(len(result["findings"]))
    total = sum(runs.values())
    failed = total - runs.get("success", 0)
    report = {
        "window": {"since": args.since, "until": args.until, "tasks": len(tasks)},
        "opus_runs": {"total": total, "by_status": dict(sorted(runs.items())),
                      "failure_rate": round(failed / total, 3) if total else None,
                      "failure_detail": dict(sorted(details.items())),
                      "success_seconds": summary(durations)},
        "opus_quality_guard": {"needs_changes_share": round(verdicts_needs / verdicts_total, 3)
                               if verdicts_total else None,
                               "findings_per_run": round(sum(findings) / len(findings), 2) if findings else None},
        "rounds": {"per_task": {str(k): v for k, v in sorted(rounds_per_task.items())},
                   "over_limit_tasks": over_limit, "over_limit_with_owner_basis": owner_basis},
        "minutes": {"freeze_to_packet": summary(packet_minutes), "freeze_to_receipt": summary(round_minutes),
                    "first_freeze_to_accepted": summary(task_minutes)},
    }
    if args.flow:
        report["flow"] = {"cards": flow_cards}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


# ------------------------------------------------------------------ record

def check_card(task_dir: Path) -> None:
    """The metrics reader only reads receipts beside a valid task card."""
    card = task_dir / "task.md"
    if not card.is_file() or card.is_symlink():
        raise UsageError(f"{task_dir} has no task.md")
    info = card.stat()
    if info.st_mode & 0o022 or info.st_size > MAX_CARD_BYTES:
        raise UsageError("task.md must not be group/other writable and must be at most 256 KiB")
    if not re.search(r"^#[ \t]+\S", card.read_text(errors="replace"), re.M):
        raise UsageError("task.md needs a '# ' heading")
    if stat.S_IMODE(task_dir.stat().st_mode) & 0o077:
        raise UsageError("the task directory must be private (0700)")
    if os.environ.get("REVIEW_ROUND_ANY_TASK_DIR") != "1":
        if task_dir.parent != TASK_STORAGE.resolve() or not RUN_ID_RE.fullmatch(task_dir.name):
            raise UsageError(f"task directory must be {TASK_STORAGE}/<YYYYMMDD-slug-uuid8>")
    children = list(task_dir.iterdir())
    if len(children) > MAX_TASK_CHILDREN or sum(c.name.startswith("review-") for c in children) > MAX_REVIEW_DIRS:
        raise UsageError("too many entries in the task directory for the metrics reader")


def lane_file(folder: Path, name: str, kind: str) -> str:
    base = Path(name).name
    if not BASENAME_RE.fullmatch(base) or not (name == base or Path(name).resolve().parent == folder):
        raise UsageError(f"{kind} file must live in {folder}: {name}")
    path = folder / base
    if not path.is_file() or path.is_symlink():
        raise UsageError(f"{kind} file not found in {folder}: {base}")
    return base


def check_result(path: Path, lane_id: str, status: str) -> None:
    if path.stat().st_size > MAX_RESULT_BYTES:
        raise UsageError(f"{lane_id}: result exceeds {MAX_RESULT_BYTES} bytes")
    try:
        result = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise UsageError(f"{lane_id}: result is not JSON ({error})") from error
    if not isinstance(result, dict) or result.get("status") != status:
        raise UsageError(f"{lane_id}: result status does not match lane status {status}")
    for key in ("findings", "evidence", "residual_risks"):
        if not isinstance(result.get(key), list):
            raise UsageError(f"{lane_id}: result needs a list '{key}'")
    if status == "needs_changes" and not result["findings"]:
        raise UsageError(f"{lane_id}: needs_changes without findings")
    if status == "accepted" and result["findings"]:
        raise UsageError(f"{lane_id}: accepted with findings")


def check_metadata(meta: dict, lane_id: str) -> None:
    def bad(why: str) -> UsageError:
        return UsageError(f"{lane_id}: runner metadata {why}")
    if not isinstance(meta.get("invocation_id"), str) or not meta["invocation_id"]:
        raise bad("has no invocation_id")
    if meta.get("model_requested") != CLAUDE_MODEL or meta.get("effort_requested") != CLAUDE_EFFORT:
        raise bad(f"is not {CLAUDE_MODEL} at {CLAUDE_EFFORT}")
    if any(key not in meta for key in TIMING_KEYS):
        raise bad("lacks the process timing keys (explicit null is required)")
    started, ended, elapsed = (meta[key] for key in TIMING_KEYS)
    iso = lambda v: isinstance(v, str) and ISO_RE.fullmatch(v) is not None  # noqa: E731
    count = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0  # noqa: E731
    no_timing = started is None and ended is None and elapsed is None
    full = iso(started) and iso(ended) and count(elapsed)
    open_end = iso(started) and ended is None and elapsed is None
    if not (no_timing or full or open_end):
        raise bad("has inconsistent process timing")
    exit_code = meta.get("exit_code")
    if meta.get("status") == "success":
        if not (exit_code == 0 and meta.get("output_published") is True
                and SHA_RE.fullmatch(str(meta.get("output_sha256"))) and full):
            raise bad("claims success without exit 0, a published output hash and full process timing")
    elif meta.get("status") not in RUNNER_FAILURE_STATUSES or meta.get("output_published") is not False \
            or not (exit_code is None or (isinstance(exit_code, int) and not isinstance(exit_code, bool))):
        raise bad("has an unknown failure status or an inconsistent publication flag")


def classified_unavailable(meta: dict) -> bool:
    """Runner-classified inability to run; a finding, malformed result or timeout never qualifies."""
    if str(meta.get("failure_detail", "")).startswith("structured_output"):
        return False  # the model ran but gave no valid structured answer: malformed
    category = meta.get("failure_category")
    return (meta.get("status") in ("nonzero_exit", "terminal_error", "stdin_io_error")
            and isinstance(category, str)
            and (category in UNAVAILABLE_CATEGORIES or (category == "unknown" and meta.get("error_envelope") is True)))


def build_lane(spec: str, folder: Path, thread_id: str, packet: str) -> dict:
    parts = spec.split(":")
    if not 2 <= len(parts) <= 4:
        raise UsageError(f"lane must be ID:STATUS[:RESULT[:METADATA]]: {spec}")
    lane_id, status = parts[0], parts[1]
    if lane_id not in LANES or status not in STATUSES:
        raise UsageError(f"lane id must be one of {sorted(LANES)} and status one of {STATUSES}: {spec}")
    result_name = parts[2] if len(parts) > 2 and parts[2] else None
    meta_name = parts[3] if len(parts) > 3 and parts[3] else None
    external = LANES[lane_id] == "external"
    if external and not meta_name:
        raise UsageError(f"{lane_id}: the external Claude lane requires its runner metadata file")
    if not external and meta_name:
        raise UsageError(f"{lane_id}: runner metadata belongs only to the external lane")
    if status != "incomplete" and not result_name:
        raise UsageError(f"{lane_id}: {status} requires its result file")
    lane: dict = {"id": lane_id, "status": status, "packet_sha256": packet}
    meta = None
    if meta_name:
        base = lane_file(folder, meta_name, "metadata")
        meta = read_json(folder / base, MAX_METADATA_BYTES)
        if meta.get("thread_id") != thread_id:
            raise UsageError(f"{lane_id}: runner metadata belongs to another thread")
        if meta.get("packet_sha256") != packet:
            raise UsageError(f"{lane_id}: runner ran on a different packet than this round's pinned packet")
        check_metadata(meta, lane_id)
        lane["metadata_file"], lane["metadata_sha256"] = base, sha256_bytes((folder / base).read_bytes())
    if result_name:
        base = lane_file(folder, result_name, "result")
        result_sha = sha256_bytes((folder / base).read_bytes())
        check_result(folder / base, lane_id, status)
        if meta is not None and not (meta.get("status") == "success" and meta.get("output_sha256") == result_sha):
            raise UsageError(f"{lane_id}: runner metadata does not confirm a successful publication of this result")
        lane["result_file"], lane["result_sha256"] = base, result_sha
    elif meta is not None and meta.get("status") == "success":
        raise UsageError(f"{lane_id}: successful runner publication but no result file given")
    lane["_meta"] = meta
    return lane


def parse_unavailable(specs: list[str], lanes: dict[str, dict], folder: Path) -> set[str]:
    """--unavailable opus  or  --unavailable sol:BASIS_FILE (native lanes keep their basis in the round)."""
    declared = set()
    for spec in specs:
        lane_id, _, basis = spec.partition(":")
        lane = lanes.get(lane_id)
        if lane is None or lane["status"] != "incomplete" or "result_file" in lane:
            raise UsageError(f"--unavailable {lane_id}: only an incomplete lane without a result can be unavailable")
        if lane["_meta"] is not None:
            if basis or not classified_unavailable(lane["_meta"]):
                raise UsageError(f"--unavailable {lane_id}: runner metadata does not classify it as unavailable")
        else:
            if not basis:
                raise UsageError(f"--unavailable {lane_id}: a native lane needs a basis file in the round directory")
            base = lane_file(folder, basis, "basis")
            path = folder / base
            if path.stat().st_size > MAX_METADATA_BYTES:
                raise UsageError(f"--unavailable {lane_id}: the basis file exceeds {MAX_METADATA_BYTES} bytes")
            data = path.read_bytes()
            if not data.strip():
                raise UsageError(f"--unavailable {lane_id}: the basis file is empty")
            lane["unavailable_basis"] = {"file": base, "sha256": sha256_bytes(data)}
        declared.add(lane_id)
    return declared


def check_group(status: str, lanes: list[dict], declared: set[str]) -> None:
    statuses = [lane["status"] for lane in lanes]
    if "needs_changes" in statuses and status != "needs_changes":
        raise UsageError("a lane has findings: the group status must be needs_changes")
    if status == "needs_changes" and "needs_changes" not in statuses:
        raise UsageError("group needs_changes requires a lane with needs_changes")
    if status == "accepted":
        rest = [lane for lane in lanes if lane["status"] != "accepted"]
        if rest and not (len(lanes) == 2 and len(rest) == 1 and rest[0]["id"] in declared):
            raise UsageError("accepted requires every lane accepted, or a two-lane group where the other lane is "
                             "declared --unavailable (handoff availability rule)")


def substantive_accept(folder: Path, receipt: dict, lane_id: str) -> bool:
    lanes = receipt.get("lanes")
    if not isinstance(lanes, list):
        return False
    for lane in lanes:
        if (not isinstance(lane, dict) or lane.get("id") != lane_id or lane.get("status") != "accepted"
                or lane.get("packet_sha256") != receipt.get("packet_sha256")):
            continue
        data = bound_file(folder, lane.get("result_file"), lane.get("result_sha256"), MAX_RESULT_BYTES)
        result = json.loads(data) if data is not None else None
        if (isinstance(result, dict) and result.get("status") == "accepted" and result.get("findings") == []
                and isinstance(result.get("evidence"), list)
                and any((isinstance(item, str) and item.strip()) or (isinstance(item, dict) and item)
                        for item in result["evidence"])):
            return True
    return False


def check_disputes(task: Path, receipt: dict) -> None:
    """Rebuild outstanding disputes from pinned closure rows; an incomplete result cannot hide one."""
    current = receipt["round"]
    earlier = sorted(int(m[1]) for path in task.glob("review-r*/group-result.json")
                     if (m := re.fullmatch(r"review-r([1-9][0-9]*)", path.parent.name)) and int(m[1]) < current)
    previous: dict = {}
    pending: dict[tuple[int, str], str] = {}
    for number in (*earlier, current):
        folder = round_dir(task, number)
        if number == current:
            group = receipt
        else:
            group = flow_json(folder / "group-result.json", MAX_RECEIPT_BYTES)
            if group.get("round") != number or group.get("group_id") != f"r{number}" or group.get("status") not in STATUSES:
                raise UsageError(f"cannot accept: unreadable receipt for round {number}")
        gap = number > 1 and previous.get("round") != number - 1
        if gap and previous.get("status") == "needs_changes":
            raise UsageError(f"cannot accept: missing receipt after findings in round {previous['round']}")
        if gap or pending or previous.get("status") == "needs_changes":
            pinned = read_json(folder / "packet.json")
            packet = Path(pinned["file"]).read_bytes()
            revision = group.get("revision_sha256")
            if (not isinstance(revision, str) or not SHA_RE.fullmatch(revision)
                    or pinned.get("round") != number or pinned.get("revision_sha256") != revision
                    or sha256_bytes(packet) != pinned.get("packet_sha256")
                    or pinned["packet_sha256"] != group.get("packet_sha256")):
                raise UsageError(f"cannot accept: closure packet does not match the receipt for round {number}")
            previous_ids = set(open_findings(task, number) or ())
            # A legacy receipt can lack explicit rows, but those gaps cannot
            # resolve a carried dispute; ambiguous dispute text still fails closed.
            required = previous_ids if number == current else set()
            disputed, explained = closure_dispositions(packet.decode(errors="replace"), required)
            carried_ids = [finding for _, finding in pending]
            if disputed - previous_ids - set(carried_ids):
                raise UsageError(f"cannot accept: unbound disputed finding in round {number}")
            for key, disputed_revision in list(pending.items()):
                _, finding = key
                parts = explained.get(finding, "").split("→")
                # With only LANE#INDEX in the packet, a collision with another
                # round's finding cannot prove which one this repair closes.
                if (group["status"] == "accepted" and finding not in disputed | previous_ids
                        and carried_ids.count(finding) == 1 and len(parts) >= 2 and all(p.strip() for p in parts)
                        and revision != disputed_revision):
                    del pending[key]
            for finding in disputed & previous_ids:
                pending[number - 1, finding] = revision
            for key in list(pending):
                lane_id = key[1].split("#", 1)[0]
                if substantive_accept(folder, group, lane_id):
                    del pending[key]
        previous = group
    if pending:
        names = ", ".join(f"r{number}/{finding}" for number, finding in sorted(pending))
        raise UsageError(f"cannot accept: disputed findings need acceptance with evidence from their original lanes "
                         f"or a later evidenced repair: {names}")


def cmd_record(args: argparse.Namespace) -> int:
    task_dir = Path(args.task_dir).resolve()
    check_card(task_dir)
    folder = round_dir(task_dir, args.round)
    receipt_path = folder / "group-result.json"
    if receipt_path.exists():
        raise UsageError(f"{receipt_path} already exists; receipts are immutable")
    for name in ("revision.json", "packet.json"):
        if not (folder / name).is_file():
            raise UsageError(f"round {args.round} has no {name}; run freeze and packet before dispatching reviewers")
    report = compare(task_dir, args.round, args.head, args.diff_file)
    if not report["unchanged"]:
        raise UsageError(f"cannot record: the reviewed state changed since it was pinned: {json.dumps(report)}")
    revision = report["frozen"]
    pinned = read_json(folder / "packet.json")
    if pinned.get("revision_sha256") != revision or not SHA_RE.fullmatch(str(pinned.get("packet_sha256"))):
        raise UsageError("packet.json is not bound to this round's revision")
    packet = pinned["packet_sha256"]
    thread_id = args.thread_id or os.environ.get("BB_THREAD_ID", "")
    if not THREAD_RE.fullmatch(thread_id):
        raise UsageError("thread id is required (--thread-id or BB_THREAD_ID)")
    lanes = [build_lane(spec, folder, thread_id, packet) for spec in args.lane]
    by_id = {lane["id"]: lane for lane in lanes}
    if len(by_id) != len(lanes):
        raise UsageError("lane ids must be unique")
    check_group(args.status, lanes, parse_unavailable(args.unavailable or [], by_id, folder))
    receipt = {"schema_version": 1, "kind": "pi-review-group", "thread_id": thread_id,
               "group_id": f"r{args.round}", "revision_sha256": revision, "recorded_at": now_iso(),
               "round": args.round, "status": args.status, "packet_sha256": packet,
               "lanes": [{k: v for k, v in lane.items() if not k.startswith("_")} for lane in lanes]}
    if args.status == "accepted":
        check_disputes(task_dir, receipt)
    data = (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode()
    if len(data) > MAX_RECEIPT_BYTES:
        raise UsageError("receipt exceeds 256 KiB")
    write_new(receipt_path, data)
    print(json.dumps({"receipt": str(receipt_path)}, ensure_ascii=False))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze", help="pin the reviewed revision")
    freeze.add_argument("--task-dir", required=True)
    freeze.add_argument("--round", type=int, required=True)
    freeze.add_argument("--target", required=True, help="reviewed project/policy directory or isolated copy")
    freeze.add_argument("--deliver", help="work tree to hand over when --target is an isolated copy")
    freeze.add_argument("--paths", nargs="*", help="limit the scope (required for non-Git targets)")
    freeze.add_argument("--head", help="remote mode: full HEAD id from the remote wrapper")
    freeze.add_argument("--diff-file", help="remote mode: diff from the remote wrapper")
    freeze.add_argument("--owner-continue", help=f"owner's basis for a round over {MAX_AUTO_ROUNDS}")
    scaffold = sub.add_parser("scaffold", help="print the standard packet header for a frozen round")
    scaffold.add_argument("--task-dir", required=True)
    scaffold.add_argument("--round", type=int, required=True)
    stats = sub.add_parser("stats", help="read-only review metrics over task cards")
    stats.add_argument("--since", help="first card date, YYYYMMDD")
    stats.add_argument("--until", help="last card date, YYYYMMDD")
    stats.add_argument("--root", help=f"task storage (default {TASK_STORAGE})")
    stats.add_argument("--flow", action="store_true", help="add per-card acceptance, transitions and per-round prepass tail")
    for name, text in (("packet", "pin the packet all lanes of the round receive"),
                       ("verify", "check revision, delivered tree and packet are unchanged"),
                       ("record", "validate lane results and write the round receipt")):
        command = sub.add_parser(name, help=text)
        command.add_argument("--task-dir", required=True)
        command.add_argument("--round", type=int, required=name != "verify")
        command.add_argument("--head")
        command.add_argument("--diff-file")
        if name == "packet":
            command.add_argument("--file", required=True)
            command.add_argument("--method-baseline", help="directory of the five verified pre-change method files")
        if name == "record":
            command.add_argument("--status", choices=STATUSES, required=True)
            command.add_argument("--lane", action="append", required=True, help="ID:STATUS[:RESULT[:METADATA]]")
            command.add_argument("--unavailable", action="append",
                                 help="opus (runner-classified) or NATIVE_ID:BASIS_FILE")
            command.add_argument("--thread-id")
    args = parser.parse_args(argv)
    handlers = {"freeze": cmd_freeze, "packet": cmd_packet, "verify": cmd_verify, "record": cmd_record,
                "scaffold": cmd_scaffold, "stats": cmd_stats}
    try:
        return handlers[args.command](args)
    except (UsageError, subprocess.CalledProcessError, OSError, json.JSONDecodeError, KeyError) as error:
        print(f"review_round: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
