#!/usr/bin/env python3
"""Black-box tests for the pinned review-probe helper."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import select
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from test_run_claude_review import RunnerTestCase
from test_review_tools import EFFORT, envelope, envelope_text

PROBE_TOOL = "mcp__review_probe__find_consumers"
STRUCTURED_TOOL = "StructuredOutput"
DIFF = (
    "diff --git a/src/calc.py b/src/calc.py\n"
    "--- a/src/calc.py\n"
    "+++ b/src/calc.py\n"
    "@@ -1,5 +1,5 @@\n"
    "-def compute_total(items):\n"
    '+def compute_total(items, *, currency=""):\n'
    "     return sum(items)\n"
    "@@ -10,3 +10,3 @@ def summary(items):\n"
    "-    total = compute_total(items)\n"
    '+    total = compute_total(items, currency="USD")\n'
    "     return total\n"
)

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class PinnedRoundMixin:
    def build_round(self, **opt):
        round_dir = self.root / "review-r1"
        if round_dir.exists():
            shutil.rmtree(round_dir)
        scratch = round_dir / "scratch"
        inputs = scratch / "inputs"
        inputs.mkdir(parents=True)
        packet = round_dir / "packet.md"
        packet.write_text("# packet\n", encoding="utf-8")
        diff = opt.get("diff", DIFF)
        data = diff.encode()
        diff_path = inputs / "revision.diff"
        diff_path.write_bytes(data)
        os.chmod(diff_path, int(opt.get("diff_mode", 0o400)))
        dsha = sha256(data)
        identity = {"mode": opt.get("mode", "git"), "paths": [], "head": "a" * 40, "diff_sha256": dsha}
        rsha = sha256(canonical(identity))
        revision = dict(identity)
        revision.update({"schema_version": 3, "round": 1, "target": str(opt.get("target", self.project)),
                         "deliver": None, "revision_sha256": opt.get("revision_sha", rsha)})
        (round_dir / "revision.json").write_text(json.dumps(revision), encoding="utf-8")
        pinned = {"schema_version": 2, "round": 1, "file": str(packet),
                  "packet_sha256": opt.get("packet_sha", sha256(packet.read_bytes())),
                  "revision_sha256": rsha,
                  "inputs": {"revision.diff": opt.get("diff_sha", dsha)}}
        (round_dir / "packet.json").write_text(json.dumps(pinned), encoding="utf-8")
        return packet, scratch, round_dir

    def probe_args(self, packet, scratch):
        return ["--effort", EFFORT, "--task-file", str(packet), "--out", str(self.out),
                "--tools-enabled", "--cwd", str(self.project), "--scratch-dir", str(scratch)]


class ProbeLaunchTest(PinnedRoundMixin, RunnerTestCase):
    def launch_argv(self):
        return json.loads(self.argv_file.read_text(encoding="utf-8"))

    def flag(self, argv, flag):
        self.assertIn(flag, argv)
        return argv[argv.index(flag) + 1]

    def allowed(self, argv):
        out = []
        for i, item in enumerate(argv):
            if item != "--allowedTools":
                continue
            for v in argv[i + 1:]:
                if v.startswith("--"):
                    break
                out.append(v)
        return out

    def test_pinned_round_launches_single_probe(self):
        packet, scratch, _ = self.build_round()
        self.install_fake_claude(envelope_text(envelope()))
        proc = self.run_runner(*self.probe_args(packet, scratch))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.launch_argv()
        self.assertNotIn("--safe-mode", argv)
        for flag in ("--restricted", "--strict-mcp-config"):
            self.assertIn(flag, argv)
        self.assertEqual(self.flag(argv, "--setting-sources"), "")
        self.assertEqual(json.loads(self.flag(argv, "--settings")), {"disableAllHooks": True})
        self.assertEqual(self.flag(argv, "--permission-mode"), "dontAsk")
        for req in ("--print", "--no-chrome", "--no-session-persistence", "--disable-slash-commands"):
            self.assertIn(req, argv)
        config = json.loads(self.flag(argv, "--mcp-config"))
        self.assertEqual(set(config), {"mcpServers"})
        servers = config["mcpServers"]
        self.assertEqual(list(servers), ["review_probe"])
        server = servers["review_probe"]
        self.assertEqual(server["type"], "stdio")
        self.assertEqual(server["toolTimeoutMs"], 600000)
        self.assertTrue(any(str(a).endswith("review_probe.mjs") for a in server["args"]))
        granted = self.allowed(argv)
        self.assertIn(PROBE_TOOL, granted)
        self.assertIn(STRUCTURED_TOOL, granted)
        self.assertEqual([t for t in granted if t.startswith("mcp__")], [PROBE_TOOL])
        prompt = self.flag(argv, "--system-prompt")
        self.assertIn("find_consumers", prompt)
        self.assertIn("once", prompt.lower())
        self.assertEqual([p.name for p in scratch.iterdir() if p.name.startswith(".review-probe-")], [])
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")

    def test_tools_off_keeps_original_launch(self):
        packet, scratch, _ = self.build_round()
        self.install_fake_claude(envelope_text(envelope()))
        args = ["--effort", EFFORT, "--task-file", str(packet), "--out", str(self.out), "--cwd", str(self.project)]
        proc = self.run_runner(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.launch_argv()
        self.assertIn("--safe-mode", argv)
        self.assertEqual(json.loads(self.flag(argv, "--mcp-config")), {"mcpServers": {}})
        self.assertEqual(self.allowed(argv), [STRUCTURED_TOOL])


    def test_invalid_pin_falls_back_to_original_tools_launch(self):
        cases = [
            ("missing_packet_json", {}),
            ("packet_hash", {"packet_sha": "0" * 64}),
            ("diff_hash", {"diff_sha": "0" * 64}),
            ("diff_mode", {"diff_mode": 0o600}),
            ("revision_sha", {"revision_sha": "0" * 64}),
            ("revision_empty", {"revision_sha": ""}),
            ("target", {"target": "/tmp/other"}),
            ("mode", {"mode": "files"}),
        ]
        for name, opts in cases:
            with self.subTest(case=name):
                packet, scratch, rd = self.build_round(**opts)
                if name == "missing_packet_json":
                    (rd / "packet.json").unlink()
                self.reset_artifacts()
                self.install_fake_claude(envelope_text(envelope()))
                proc = self.run_runner(*self.probe_args(packet, scratch))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                argv = self.launch_argv()
                self.assertIn("--safe-mode", argv)
                self.assertEqual(json.loads(self.flag(argv, "--mcp-config")), {"mcpServers": {}})
                self.assertNotIn(PROBE_TOOL, self.allowed(argv))


class ProbeSymlinkTest(PinnedRoundMixin, RunnerTestCase):
    def test_symlinks_keep_original_launch(self):
        for case in ("diff_symlink", "packet_json_symlink"):
            with self.subTest(case=case):
                packet, scratch, rd = self.build_round()
                if case == "diff_symlink":
                    link = scratch / "inputs" / "revision.diff"
                    real = self.root / "real-diff"
                    os.replace(link, real)
                    os.symlink(real, link)
                else:
                    link = rd / "packet.json"
                    real = self.root / "real-packet.json"
                    os.replace(link, real)
                    os.symlink(real, link)
                self.reset_artifacts()
                self.install_fake_claude(envelope_text(envelope()))
                proc = self.run_runner(*self.probe_args(packet, scratch))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
                self.assertIn("--safe-mode", argv)
                cfg = json.loads(argv[argv.index("--mcp-config") + 1])
                self.assertEqual(cfg, {"mcpServers": {}})

class ProbeClient:
    def __init__(self, command, args):
        self.proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
        self.buf = b""

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode())
        self.proc.stdin.flush()

    def recv(self, timeout=20):
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            raise AssertionError("MCP server did not answer in time")
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        if not chunk:
            raise AssertionError("MCP server closed stdout")
        self.buf += chunk
        while b"\n" not in self.buf:
            ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
            if not ready:
                raise AssertionError("incomplete MCP message")
            self.buf += os.read(self.proc.stdout.fileno(), 65536)
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def request(self, mid, method, params=None):
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        return self.recv()

    def initialize(self):
        self.send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "synthetic", "version": "0"}}})
        first = self.recv()
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return first

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()


class ProbeServerTest(PinnedRoundMixin, RunnerTestCase):
    def start_client(self):
        packet, scratch, _ = self.build_round()
        proc = self.run_runner(*self.probe_args(packet, scratch), "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        preview = json.loads(proc.stdout)
        cmd = preview["command"]
        config = json.loads(cmd[cmd.index("--mcp-config") + 1])
        server = config["mcpServers"]["review_probe"]
        client = ProbeClient(server["command"], server["args"])
        self.addCleanup(client.close)
        return client

    def test_initialize_and_tools_list_one_tool(self):
        client = self.start_client()
        first = client.initialize()
        info = first["result"]["serverInfo"]
        self.assertEqual(info["name"], "review_probe")
        self.assertIn("tools", first["result"]["capabilities"])
        listed = client.request(2, "tools/list")
        tools = listed["result"]["tools"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "find_consumers")
        schema = tools[0]["inputSchema"]
        self.assertEqual(schema["required"], ["symbol"])
        self.assertEqual(schema["properties"]["symbol"]["type"], "string")

    def call_tool(self, client, mid, name, args):
        return client.request(mid, "tools/call", {"name": name, "arguments": args})

    def test_unknown_tool_and_invalid_symbols_refused(self):
        client = self.start_client()
        client.initialize()
        unknown = self.call_tool(client, 2, "other_tool", {"symbol": "compute_total"})
        self.assertEqual(unknown["error"]["code"], -32602)
        bad_symbols = ["", "café", "a b", "a;b", "compute-total", "x" * 81]
        for index, symbol in enumerate(bad_symbols):
            resp = self.call_tool(client, 10 + index, "find_consumers", {"symbol": symbol})
            self.assertTrue(resp["result"].get("isError"), resp)
            payload = json.loads(resp["result"]["content"][0]["text"])
            self.assertEqual(payload["status"], "invalid_symbol")
            self.assertEqual(payload["locations"], [])
        for index, args in enumerate(({}, {"symbol": "compute_total", "extra": 1})):
            resp = self.call_tool(client, 30 + index, "find_consumers", args)
            self.assertTrue(resp["result"].get("isError"), resp)

    def test_one_call_per_launch_and_no_match_is_advisory(self):
        client = self.start_client()
        client.initialize()
        first = self.call_tool(client, 2, "find_consumers", {"symbol": "absent_symbol_xyz"})
        self.assertIsNone(first.get("error"), first)
        self.assertFalse(first["result"].get("isError", False), first)
        payload = json.loads(first["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "no_match")
        self.assertEqual(payload["locations"], [])
        gap = payload["gap"].lower()
        self.assertIn("may miss", gap)
        self.assertIn("not a review verdict", gap)
        second = self.call_tool(client, 3, "find_consumers", {"symbol": "compute_total"})
        self.assertTrue(second["result"].get("isError"), second)
        again = json.loads(second["result"]["content"][0]["text"])
        self.assertEqual(again["status"], "already_used")

    def test_requests_before_initialize_refused(self):
        client = self.start_client()
        early = client.request(1, "tools/list")
        self.assertEqual(early["error"]["code"], -32002)



class ProbeSdkTest(unittest.TestCase):
    FAKE_KEY = "sk-fake-test-key-not-a-secret"
    HELPER = SCRIPT_DIR / "test_review_probe_sdk.mjs"

    def run_sdk(self, mode):
        node = shutil.which("node") or "/opt/homebrew/bin/node"
        proc = subprocess.run([node, str(self.HELPER), mode], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def header(self, headers, name):
        for key, value in headers.items():
            if key.lower() == name.lower():
                return value
        return None

    def test_sdk_success_sends_session_header_and_only_signals(self):
        data = self.run_sdk("success")
        self.assertEqual(len(data["calls"]), 1)
        call = data["calls"][0]
        self.assertEqual(call["url"], "https://opencode.ai/inference/go/openai/v1/chat/completions")
        session = self.header(call["headers"], "x-opencode-session")
        self.assertIsInstance(session, str)
        self.assertTrue(session.strip())
        auth = self.header(call["headers"], "authorization")
        self.assertEqual(auth, "Bearer " + self.FAKE_KEY)
        body = json.loads(call["body"])
        self.assertEqual(body["model"], "deepseek-v4.1-flash")
        self.assertEqual(body.get("thinking"), {"type": "disabled"})
        raw = call["body"]
        for forbidden in ("secret_symbol", "src/secret.py", "secret.py", "return x",
                          "helper =", "UNCHANGED"):
            self.assertNotIn(forbidden, raw)
        user = next(m for m in body["messages"] if m["role"] == "user")
        signals = json.loads(user["content"])
        self.assertEqual([s["id"] for s in signals], [1, 2, 3, 4, 5])
        for signal in signals:
            self.assertEqual(set(signal), {"id", "call", "import", "arity", "context"})
            self.assertIsInstance(signal["context"], str)
            self.assertIn(signal["context"], ("added", "removed", "context"))
        value = data["outcome"]["value"]
        self.assertEqual(value["status"], "suggestions")
        self.assertEqual(len(value["locations"]), 2)
        got = {(loc["path"], loc["line"], loc["side"]) for loc in value["locations"]}
        self.assertEqual(got, {("src/secret.py", 1, "old"), ("src/secret.py", 2, "new")})

    def test_sdk_invalid_model_ids_refused_to_local_candidates(self):
        expected = {("src/secret.py", 1, "old"), ("src/secret.py", 1, "new"),
                    ("src/secret.py", 2, "new"), ("src/secret.py", 20, "old"),
                    ("src/secret.py", 21, "new")}
        for mode in ("unknown_id", "duplicate", "malformed"):
            with self.subTest(mode=mode):
                data = self.run_sdk(mode)
                self.assertEqual(len(data["calls"]), 1)
                call = data["calls"][0]
                self.assertTrue(self.header(call["headers"], "x-opencode-session"))
                value = data["outcome"]["value"]
                self.assertEqual(value["status"], "local_only")
                got = {(loc["path"], loc["line"], loc["side"]) for loc in value["locations"]}
                self.assertEqual(got, expected)
                self.assertIn("not a review verdict", value["gap"].lower())

    def test_sdk_429_go_quota_distinct_from_plain_429_and_400(self):
        quota = self.run_sdk("429_quota")
        self.assertEqual(len(quota["calls"]), 1)
        self.assertEqual(quota["outcome"], {"value": {"quota": True}})
        self.assertTrue(self.header(quota["calls"][0]["headers"], "x-opencode-session"))
        for mode in ("429_plain", "400"):
            with self.subTest(mode=mode):
                data = self.run_sdk(mode)
                self.assertEqual(len(data["calls"]), 1)
                self.assertEqual(data["outcome"], {"value": {}})
                self.assertNotEqual(data["outcome"]["value"], {"quota": True})

    def test_sdk_cancellation_aborts_request_without_answer(self):
        cancel = self.run_sdk("cancel")
        self.assertEqual(len(cancel["calls"]), 1)
        self.assertTrue(cancel["outcome"].get("rejected"), cancel)
        self.assertEqual(cancel["outcome"].get("name"), "AbortError")
        self.assertLess(cancel["outcome"]["ms"], 3000)
        pre = self.run_sdk("abort_pre")
        self.assertEqual(len(pre["calls"]), 0)
        self.assertTrue(pre["outcome"].get("rejected"), pre)
        self.assertEqual(pre["outcome"].get("name"), "AbortError")

    def test_serve_long_line_within_budget_without_network(self):
        data = self.run_sdk("serve_long")
        value = data["outcome"]["value"]
        self.assertLess(value["elapsed"], 12000)
        self.assertEqual(value["rankCalls"], 1)
        self.assertFalse(value["symbolLeaked"])
        answer = value["answer"]
        self.assertFalse(answer["result"].get("isError"), answer)
        payload = json.loads(answer["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "suggestions")
        self.assertEqual(payload["locations"], [{"path": "src/long.py", "line": 1, "side": "new"}])

    def test_serve_expired_request_does_not_start_ranking(self):
        data = self.run_sdk("serve_expired")
        value = data["outcome"]["value"]
        self.assertEqual(value["rankCalls"], 0)
        self.assertEqual(value["timerDelays"], [600000])
        self.assertEqual(value["virtualElapsed"], 600001)
        self.assertLess(value["elapsed"], 3000)
        answer = value["answer"]
        self.assertTrue(answer["result"].get("isError"), answer)
        payload = json.loads(answer["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "cancelled")
        self.assertEqual(payload["locations"], [])

if __name__ == "__main__":
    unittest.main()
