"""Regression tests for zero-dependency MCP stdio server and grouped context categories."""

from __future__ import annotations

import concurrent.futures
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

import core  # noqa: E402
import habits  # noqa: E402
import mcp_stdio  # noqa: E402


class TestZeroDepMcpStdio(unittest.TestCase):
    def test_server_runs_with_python_dash_S_isolated_and_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td) / "home"
            fake_data = Path(td) / "plugin_data"
            fake_home.mkdir(parents=True, exist_ok=True)
            fake_data.mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["USERPROFILE"] = str(fake_home)
            env["CONTEXT_CARD_DATA_DIR"] = str(fake_data)
            env["CONTEXT_CARD_INTERNAL_SUBPROCESS"] = "1"
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"

            proc = subprocess.Popen(
                [sys.executable, "-S", str(PLUGIN_ROOT / "server.py"), f"--data-dir={fake_data}"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
            )
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

            lines_q: queue.Queue[str] = queue.Queue()

            def _reader() -> None:
                assert proc.stdout is not None
                for ln in proc.stdout:
                    lines_q.put(ln)

            reader_t = threading.Thread(target=_reader, daemon=True)
            reader_t.start()

            try:
                def rpc(msg: dict, timeout: float = 5.0) -> dict | None:
                    proc.stdin.write(json.dumps(msg) + "\n")
                    proc.stdin.flush()
                    if "id" not in msg:
                        return None
                    try:
                        line = lines_q.get(timeout=timeout)
                    except queue.Empty:
                        proc.terminate()
                        stderr_snap = ""
                        try:
                            _, stderr_snap = proc.communicate(timeout=2)
                        except Exception:
                            pass
                        self.fail(
                            f"Timed out waiting for response to {msg.get('method')!r}; stderr={stderr_snap!r}"
                        )
                    return json.loads(line)

                init = rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {"name": "unittest", "version": "1.0"},
                        },
                    }
                )
                assert init is not None
                self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
                self.assertIn("tools", init["result"]["capabilities"])
                self.assertIn("resources", init["result"]["capabilities"])

                # Unknown protocol version must negotiate back to server's supported default
                init_unknown = rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 101,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2099-01-01",
                            "capabilities": {},
                            "clientInfo": {"name": "unittest", "version": "1.0"},
                        },
                    }
                )
                assert init_unknown is not None
                self.assertEqual(
                    init_unknown["result"]["protocolVersion"],
                    mcp_stdio.StdioMCPServer.DEFAULT_PROTOCOL_VERSION,
                )

                rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})

                ping = rpc({"jsonrpc": "2.0", "id": 2, "method": "ping"})
                assert ping is not None
                self.assertEqual(ping["result"], {})

                tools_resp = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
                assert tools_resp is not None
                tools = tools_resp["result"]["tools"]
                tool_names = [t["name"] for t in tools]
                self.assertIn("open_context_card", tool_names)
                self.assertIn("app_get_context_snapshot", tool_names)
                open_tool = next(t for t in tools if t["name"] == "open_context_card")
                self.assertEqual(open_tool["_meta"]["ui"]["resourceUri"], "ui://context-card/app.html")
                self.assertNotIn("ctx", open_tool["inputSchema"]["properties"])

                res_list = rpc({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
                assert res_list is not None
                resources = res_list["result"]["resources"]
                self.assertEqual(len(resources), 1)
                self.assertEqual(resources[0]["uri"], "ui://context-card/app.html")
                self.assertEqual(resources[0]["mimeType"], "text/html;profile=mcp-app")

                res_read = rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "resources/read",
                        "params": {"uri": "ui://context-card/app.html"},
                    }
                )
                assert res_read is not None
                contents = res_read["result"]["contents"]
                self.assertEqual(len(contents), 1)
                self.assertEqual(contents[0]["mimeType"], "text/html;profile=mcp-app")
                self.assertEqual(contents[0]["_meta"], {"ui": {"prefersBorder": False}})
                self.assertIn("<!doctype html>", contents[0]["text"].lower())

                # Invalid boolean type ("false" string) must fail with -32602 without invoking handler
                bad_call = rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "app_save_llm_key",
                            "arguments": {"clear_key": "false"},
                        },
                    }
                )
                assert bad_call is not None
                self.assertIn("error", bad_call)
                self.assertEqual(bad_call["error"]["code"], -32602)
                self.assertFalse((fake_data / "llm_config.json").exists())

                proc.stdin.close()
                rc = proc.wait(timeout=5)
                reader_t.join(timeout=2)
                stderr_out = proc.stderr.read()
                self.assertEqual(rc, 0, f"Unexpected exit {rc}, stderr={stderr_out!r}")
                self.assertEqual(stderr_out, "")
                # Isolated test subprocess must never create runtime_state.db
                self.assertFalse((fake_data / "runtime_state.db").exists())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=3)
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    try:
                        if stream and not stream.closed:
                            stream.close()
                    except OSError:
                        pass

    def test_runtime_type_validation_blocks_wrong_types_and_missing_required(self) -> None:
        srv = mcp_stdio.StdioMCPServer("test-validation")
        invoked: list[tuple] = []

        @srv.tool(name="toggle")
        def toggle(enabled: bool, count: int = 1, label: str | None = None) -> mcp_stdio.CallToolResult:
            invoked.append((enabled, count, label))
            return mcp_stdio.CallToolResult(
                content=[mcp_stdio.TextContent(type="text", text="ok")],
                structuredContent={"enabled": enabled, "count": count, "label": label},
            )

        # String "false" for boolean must return -32602 and never invoke handler
        r1 = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "toggle", "arguments": {"enabled": "false"}},
            }
        )
        assert r1 is not None
        self.assertEqual(r1["error"]["code"], -32602)
        self.assertEqual(invoked, [])

        # Missing required parameter must return -32602
        r2 = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "toggle", "arguments": {}},
            }
        )
        assert r2 is not None
        self.assertEqual(r2["error"]["code"], -32602)
        self.assertEqual(invoked, [])

        # Bool passed to int must be rejected
        r3 = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "toggle", "arguments": {"enabled": True, "count": True}},
            }
        )
        assert r3 is not None
        self.assertEqual(r3["error"]["code"], -32602)
        self.assertEqual(invoked, [])

        # Valid call with nullable label=None succeeds
        r4 = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "toggle", "arguments": {"enabled": False, "count": 3, "label": None}},
            }
        )
        assert r4 is not None
        self.assertEqual(r4["result"]["structuredContent"], {"enabled": False, "count": 3, "label": None})
        self.assertEqual(invoked, [(False, 3, None)])

    def test_context_meta_and_custom_context_param_name(self) -> None:
        srv = mcp_stdio.StdioMCPServer("test-meta")
        seen_meta: list[dict | None] = []

        @srv.tool(name="probe")
        def probe(x: int = 1, context: mcp_stdio.Context | None = None) -> mcp_stdio.CallToolResult:
            seen_meta.append(context.request_context.meta if context else None)
            return mcp_stdio.CallToolResult(
                content=[mcp_stdio.TextContent(type="text", text=f"x={x}")],
                structuredContent={"x": x},
            )

        tools_list = srv.handle_message({"jsonrpc": "2.0", "id": 8, "method": "tools/list"})
        assert tools_list is not None
        self.assertNotIn("context", tools_list["result"]["tools"][0]["inputSchema"]["properties"])

        resp = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "probe",
                    "arguments": {"x": 42, "ignored_extra": True},
                    "_meta": {"conversationId": "conv-abc-123"},
                },
            }
        )
        assert resp is not None
        self.assertEqual(resp["result"]["structuredContent"], {"x": 42})
        self.assertEqual(seen_meta, [{"conversationId": "conv-abc-123"}])

    def test_protocol_version_negotiation(self) -> None:
        srv = mcp_stdio.StdioMCPServer("test-proto")
        r_known = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        )
        assert r_known is not None
        self.assertEqual(r_known["result"]["protocolVersion"], "2025-06-18")

        r_unknown = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {"protocolVersion": "1999-12-31"},
            }
        )
        assert r_unknown is not None
        self.assertEqual(r_unknown["result"]["protocolVersion"], srv.DEFAULT_PROTOCOL_VERSION)

    def test_jsonrpc_envelope_and_batch_handling(self) -> None:
        srv = mcp_stdio.StdioMCPServer("test-envelope")
        called: list[str] = []

        @srv.tool(name="mut")
        def mut(tag: str = "a") -> mcp_stdio.CallToolResult:
            called.append(tag)
            return mcp_stdio.CallToolResult(
                content=[mcp_stdio.TextContent(type="text", text=tag)],
                structuredContent={"tag": tag},
            )

        # Missing or wrong jsonrpc version must return -32600 without invoking handler
        r_bad_ver = srv.handle_message(
            {"id": 1, "method": "tools/call", "params": {"name": "mut", "arguments": {"tag": "bad"}}}
        )
        assert isinstance(r_bad_ver, dict)
        self.assertEqual(r_bad_ver["error"]["code"], -32600)

        # Invalid id type (dict/bool) must return -32600 without invoking handler
        r_bad_id = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": True,
                "method": "tools/call",
                "params": {"name": "mut", "arguments": {"tag": "bad-id"}},
            }
        )
        assert isinstance(r_bad_id, dict)
        self.assertEqual(r_bad_id["error"]["code"], -32600)
        self.assertEqual(called, [])

        # Empty batch returns -32600
        r_empty = srv.handle_message([])
        assert isinstance(r_empty, dict)
        self.assertEqual(r_empty["error"]["code"], -32600)

        # Mixed batch with request + notification returns only request response
        r_batch = srv.handle_message(
            [
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 10, "method": "ping"},
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "mut", "arguments": {"tag": "ok"}},
                },
            ]
        )
        assert isinstance(r_batch, list)
        self.assertEqual([item["id"] for item in r_batch], [10, 11])
        self.assertEqual(called, ["ok"])

        # Notification-only batch returns None
        self.assertIsNone(
            srv.handle_message([{"jsonrpc": "2.0", "method": "notifications/initialized"}])
        )


class TestConcurrentAuthConfig(unittest.TestCase):
    def test_concurrent_save_and_clear_llm_config_is_thread_safe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            cfg_path = data_dir / "llm_config.json"
            with (
                mock.patch.object(habits, "DATA_DIR", data_dir),
                mock.patch.object(habits, "LLM_CONFIG_PATH", cfg_path),
                mock.patch.object(habits, "_LLM_CFG_CACHE", None),
                mock.patch.object(habits, "_candidate_llm_config_paths", return_value=[cfg_path]),
                mock.patch.object(habits, "has_sibling_llm_config", return_value=False),
            ):
                def worker(idx: int) -> None:
                    for step in range(12):
                        if (idx + step) % 5 == 0:
                            habits.save_llm_config(clear_key=True)
                        else:
                            habits.save_llm_config(
                                provider="gemini",
                                api_key=f"test-key-{idx}-{step}",
                                model="gemini-2.5-flash-lite",
                            )
                        habits.resolve_llm_config()

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    futs = [pool.submit(worker, i) for i in range(8)]
                    for fut in futs:
                        fut.result()

                # Final save leaves clean, valid JSON with no leftover temp files
                habits.save_llm_config(provider="gemini", api_key="final-valid-key")
                self.assertTrue(cfg_path.is_file())
                loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(loaded.get("api_key"), "final-valid-key")
                leftovers = [p for p in data_dir.iterdir() if p.name.endswith(".tmp")]
                self.assertEqual(leftovers, [])


class TestGroupedContextCategories(unittest.TestCase):
    def test_category_groups_align_with_native_three_buckets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td) / "transcript.jsonl"
            skill_path = Path(td) / "demo-skill" / "SKILL.md"
            skill_path.parent.mkdir(parents=True, exist_ok=True)
            skill_path.write_text("---\nname: demo-skill\n---\n" + ("hello " * 400), encoding="utf-8")

            rows = [
                {"type": "USER_INPUT", "content": "Please inspect demo-skill"},
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "MODEL_GEMINI_4",
                    "input_tokens": 20000,
                    "cache_read_tokens": 0,
                    "output_tokens": 120,
                    "content": "Reading skill",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(skill_path)}}],
                },
                {
                    "type": "GENERIC",
                    "content": "---\nname: demo-skill\n---\n" + ("hello " * 400),
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "MODEL_GEMINI_4",
                    "input_tokens": 2500,
                    "cache_read_tokens": 20000,
                    "output_tokens": 200,
                    "thinking": "Reasoning about the skill content",
                    "content": "Done reading the skill.",
                    "status": "DONE",
                },
            ]
            tpath.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            parsed = core.parse_transcript(
                "11111111-2222-3333-4444-555555555555",
                tpath,
                ws_hint=td,
            )
            groups = {g["key"]: g for g in parsed["category_groups"]}
            self.assertEqual(
                list(groups.keys()),
                ["instructions_and_tools", "conversation", "free"],
            )
            self.assertEqual(
                groups["instructions_and_tools"]["tokens"] + groups["conversation"]["tokens"],
                parsed["used_tokens"],
            )
            cats = {c["key"]: c for c in parsed["categories"]}
            self.assertIn("loaded_skills", cats)
            self.assertEqual(cats["loaded_skills"]["group"], "conversation")
            self.assertGreater(cats["loaded_skills"]["tokens"], 0)
            self.assertEqual(cats["skills"]["group"], "instructions_and_tools")
            self.assertEqual(cats["system_tools"]["group"], "instructions_and_tools")
            self.assertEqual(cats["messages"]["group"], "conversation")
            self.assertEqual(cats["free_space"]["group"], "free")

    def test_large_skill_read_then_input_shrink_preserves_baseline_and_totals(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td) / "transcript.jsonl"
            skill_path = Path(td) / "huge-skill" / "SKILL.md"
            skill_path.parent.mkdir(parents=True, exist_ok=True)
            big_body = "---\nname: huge-skill\n---\n" + ("detailed instructions " * 1500)
            skill_path.write_text(big_body, encoding="utf-8")

            rows = [
                {"type": "USER_INPUT", "content": "Load huge skill"},
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "MODEL_GEMINI_4",
                    "input_tokens": 20000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                    "content": "Reading",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(skill_path)}}],
                },
                {"type": "GENERIC", "content": big_body},
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "MODEL_GEMINI_4",
                    "input_tokens": 15000,
                    "cache_read_tokens": 20000,
                    "output_tokens": 100,
                    "content": "Loaded huge skill",
                },
                # Input shrinks significantly on the next call (e.g., server-side trim)
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "MODEL_GEMINI_4",
                    "input_tokens": 2000,
                    "cache_read_tokens": 19500,
                    "output_tokens": 80,
                    "content": "Continued after trim",
                    "status": "DONE",
                },
            ]
            tpath.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            parsed = core.parse_transcript(
                "22222222-3333-4444-5555-666666666666",
                tpath,
                ws_hint=td,
            )
            groups = {g["key"]: g for g in parsed["category_groups"]}
            # Turn 1 baseline (~20000 - tiny user prompt) stays intact
            self.assertGreater(groups["instructions_and_tools"]["tokens"], 19500)
            self.assertLessEqual(groups["instructions_and_tools"]["tokens"], 20000)
            # Group sum strictly equals total used_tokens, and no negative buckets exist
            self.assertEqual(
                groups["instructions_and_tools"]["tokens"] + groups["conversation"]["tokens"],
                parsed["used_tokens"],
            )
            for cat in parsed["categories"]:
                self.assertGreaterEqual(cat["tokens"], 0, f"Negative tokens in {cat['key']}")

    def test_dist_app_html_includes_grouped_context_ui(self) -> None:
        html = (PLUGIN_ROOT / "dist" / "app.html").read_text(encoding="utf-8")
        self.assertIn("cat-group-head", html)
        self.assertIn("toggle-group-instr", html)
        self.assertIn("toggle-group-conv", html)
        self.assertIn("instructions_and_tools", html)
        self.assertIn("aria-expanded", html)
        self.assertIn("cat-children-instr", html)
        self.assertIn("cat-children-conv", html)

    def test_agy_onboarding_error_never_swallowed_in_ui_decision_matrix(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        state_mod = (PLUGIN_ROOT / "ui" / "src" / "suggest_state.ts").as_uri()
        js = f"""
import assert from 'node:assert/strict';
import {{ decideSuggestRender }} from {json.dumps(state_mod)};

// 1. Fresh idle session with no auth configured must show auth setup (not generic idle)
assert.deepEqual(
  decideSuggestRender({{
    suggestionStatus: 'idle',
    autoSuggest: true,
    authMode: 'none',
    onboardingStatus: 'idle',
    isSent: false,
    hasDraftText: false,
  }}),
  {{ bodyMode: 'needs_auth_setup', showStandaloneOnboardingError: false }},
);

// 2. Onboarding error in needs_key or idle+none renders inline inside needs_auth_setup
for (const st of ['needs_key', 'idle']) {{
  assert.deepEqual(
    decideSuggestRender({{
      suggestionStatus: st,
      autoSuggest: true,
      authMode: 'none',
      onboardingStatus: 'error',
      isSent: false,
      hasDraftText: false,
    }}),
    {{ bodyMode: 'needs_auth_setup', showStandaloneOnboardingError: false }},
  );
}}

// 3. Onboarding error in EVERY non-setup state must surface standalone error banner
const nonSetupCases = [
  {{ suggestionStatus: 'idle', autoSuggest: true, authMode: 'gemini', isSent: false, expected: 'idle' }},
  {{ suggestionStatus: 'idle', autoSuggest: false, authMode: 'none', isSent: false, expected: 'idle' }},
  {{ suggestionStatus: 'working', autoSuggest: true, authMode: 'none', isSent: false, expected: 'working' }},
  {{ suggestionStatus: 'disabled', autoSuggest: false, authMode: 'none', isSent: false, expected: 'disabled' }},
  {{ suggestionStatus: 'ready', autoSuggest: true, authMode: 'gemini', isSent: false, expected: 'ready' }},
  {{ suggestionStatus: 'error', autoSuggest: true, authMode: 'gemini', isSent: false, expected: 'error' }},
  {{ suggestionStatus: 'ready', autoSuggest: true, authMode: 'gemini', isSent: true, expected: 'sent' }},
];
for (const tc of nonSetupCases) {{
  assert.deepEqual(
    decideSuggestRender({{
      suggestionStatus: tc.suggestionStatus,
      autoSuggest: tc.autoSuggest,
      authMode: tc.authMode,
      onboardingStatus: 'error',
      isSent: tc.isSent,
      hasDraftText: true,
    }}),
    {{ bodyMode: tc.expected, showStandaloneOnboardingError: true }},
  );
}}

// 4. Active installing / signing_in takes top priority without duplicate error banner
for (const ob of ['installing', 'signing_in']) {{
  assert.deepEqual(
    decideSuggestRender({{
      suggestionStatus: 'idle',
      autoSuggest: true,
      authMode: 'none',
      onboardingStatus: ob,
      isSent: false,
      hasDraftText: false,
    }}),
    {{ bodyMode: 'onboarding_active', showStandaloneOnboardingError: false }},
  );
}}
console.log('ALL_UI_STATE_CASES_OK');
"""
        proc = subprocess.run(
            [node, "--input-type=module", "-e", js],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"node test failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("ALL_UI_STATE_CASES_OK", proc.stdout)

        html = (PLUGIN_ROOT / "dist" / "app.html").read_text(encoding="utf-8")
        self.assertIn("dismiss-agy-onboard", html)
        self.assertIn("byok-box.is-error", html)
        self.assertIn("byok-note.is-error", html)
        self.assertIn("Retry Google Sign-In", html)


if __name__ == "__main__":
    unittest.main()
