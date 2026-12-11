#!/usr/bin/env python3
"""Cross-platform & Windows compatibility regression tests for Context Card."""

from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

import configure_windows  # noqa: E402
import core  # noqa: E402
import habits  # noqa: E402
import server  # noqa: E402


class _FakeKernel32:
    def __init__(self, *, handle: int = 123, exit_code: int = 259, get_exit_ok: int = 1, last_error: int = 0) -> None:
        self._handle = handle
        self._exit_code = exit_code
        self._get_exit_ok = get_exit_ok
        self._last_error = last_error
        self.closed_handles: list[int] = []
        self.open_calls: list[tuple[int, int, int]] = []

        class _Fn:
            def __init__(self, impl):
                self._impl = impl
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                return self._impl(*args)

        self.OpenProcess = _Fn(self._open_process)
        self.GetExitCodeProcess = _Fn(self._get_exit_code)
        self.CloseHandle = _Fn(self._close_handle)

    def _open_process(self, access: int, inherit: int, pid: int) -> int:
        self.open_calls.append((access, inherit, pid))
        return self._handle

    def _get_exit_code(self, handle: int, out_ptr) -> int:
        if self._get_exit_ok:
            out_ptr._obj.value = self._exit_code
        return self._get_exit_ok

    def _close_handle(self, handle: int) -> int:
        self.closed_handles.append(handle)
        return 1


class TestWindowsPidAlive(unittest.TestCase):
    def test_win32_uses_open_process_and_never_calls_os_kill(self) -> None:
        fake_alive = _FakeKernel32(handle=42, exit_code=259)
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(os, "kill", side_effect=AssertionError("os.kill must never be called on win32")),
            mock.patch.object(ctypes, "WinDLL", create=True, return_value=fake_alive),
        ):
            self.assertTrue(core.pid_alive(4321))
            self.assertEqual(fake_alive.closed_handles, [42])

        fake_dead = _FakeKernel32(handle=43, exit_code=0)
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(os, "kill", side_effect=AssertionError("os.kill must never be called on win32")),
            mock.patch.object(ctypes, "WinDLL", create=True, return_value=fake_dead),
        ):
            self.assertFalse(core.pid_alive(4321))
            self.assertEqual(fake_dead.closed_handles, [43])

        # ACCESS_DENIED (5) means process exists under another privilege level -> alive
        fake_denied = _FakeKernel32(handle=0)
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(os, "kill", side_effect=AssertionError("os.kill must never be called on win32")),
            mock.patch.object(ctypes, "WinDLL", create=True, return_value=fake_denied),
            mock.patch.object(ctypes, "get_last_error", create=True, return_value=5),
        ):
            self.assertTrue(core.pid_alive(4321))

        # Invalid parameter (87) -> dead
        fake_missing = _FakeKernel32(handle=0)
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(os, "kill", side_effect=AssertionError("os.kill must never be called on win32")),
            mock.patch.object(ctypes, "WinDLL", create=True, return_value=fake_missing),
            mock.patch.object(ctypes, "get_last_error", create=True, return_value=87),
        ):
            self.assertFalse(core.pid_alive(4321))

        self.assertFalse(core.pid_alive(0))
        self.assertFalse(core.pid_alive(-10))


class TestWindowsPathsAndSqliteUri(unittest.TestCase):
    def test_connect_sqlite_ro_handles_spaces_and_special_chars(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ctx card #1 ") as td:
            db = Path(td) / "conversation_summaries.db"
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE t (x TEXT)")
            conn.execute("INSERT INTO t VALUES ('ok')")
            conn.commit()
            conn.close()

            ro = core.connect_sqlite_ro(db, timeout=0.5)
            try:
                self.assertEqual(ro.execute("SELECT x FROM t").fetchone()[0], "ok")
                with self.assertRaises(sqlite3.OperationalError):
                    ro.execute("INSERT INTO t VALUES ('nope')")
            finally:
                ro.close()

    def test_uri_to_local_path_handles_windows_file_uris_and_spaces(self) -> None:
        p1 = core.uri_to_local_path("file:///C:/Users/dzhan/My%20Project", require_exists=False)
        self.assertEqual(p1, "C:/Users/dzhan/My Project")

        p2 = core.uri_to_local_path('["file:///D:/work/repo%201"]', require_exists=False)
        self.assertEqual(p2, "D:/work/repo 1")

        p3 = core.uri_to_local_path(r"C:\Users\dzhan\Downloads\project", require_exists=False)
        self.assertEqual(p3, r"C:\Users\dzhan\Downloads\project")

        with tempfile.TemporaryDirectory(prefix="ws with space ") as td:
            uri = Path(td).resolve().as_uri()
            self.assertEqual(core.uri_to_local_path(uri, require_exists=True), str(Path(td).resolve()))

    def test_is_temp_path_and_skill_md_path_cross_platform(self) -> None:
        self.assertTrue(core.is_temp_path("/tmp/ctx_card_agy_123"))
        self.assertTrue(core.is_temp_path(r"C:\Users\dzhan\AppData\Local\Temp\ctx_card_agy_123"))
        self.assertFalse(core.is_temp_path(r"C:\Users\dzhan\Documents\repo"))

        self.assertTrue(core.is_skill_md_path("/home/u/.gemini/skills/foo/SKILL.md"))
        self.assertTrue(core.is_skill_md_path(r"C:\Users\dzhan\.gemini\antigravity\builtin\skills\foo\SKILL.md"))
        self.assertFalse(core.is_skill_md_path(r"C:\Users\dzhan\README.md"))

    def test_extract_abs_path_candidates_supports_windows_and_posix(self) -> None:
        win_cands = core._extract_abs_path_candidates(r'python C:\Users\dzhan\repo\app.py --flag')
        self.assertTrue(any(c.startswith(r"C:\Users\dzhan\repo\app.py") for c in win_cands))
        posix_cands = core._extract_abs_path_candidates("cat /home/claw/repo/app.py")
        self.assertIn("/home/claw/repo/app.py", posix_cands)

    def test_replace_with_retry_succeeds_after_transient_win32_permission_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "a.tmp"
            dst = Path(td) / "a.json"
            src.write_text("new", encoding="utf-8")
            dst.write_text("old", encoding="utf-8")

            real_replace = os.replace
            calls = {"n": 0}

            def flaky_replace(a: str, b: str) -> None:
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError("WinError 32 sharing violation")
                real_replace(a, b)

            with mock.patch.object(sys, "platform", "win32"), mock.patch.object(os, "replace", side_effect=flaky_replace):
                core.replace_with_retry(src, dst)
            self.assertEqual(calls["n"], 3)
            self.assertEqual(dst.read_text(encoding="utf-8"), "new")


class TestConfigureWindows(unittest.TestCase):
    def test_configure_windows_writes_bom_free_utf8_and_cmd_safe_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            py_with_space = r"C:\Program Files\Python312\python.exe"
            mcp_p, hooks_p = configure_windows.configure_plugin(root, python_exe=py_with_space, windows=True)

            # Must be UTF-8 without BOM
            self.assertFalse(mcp_p.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertFalse(hooks_p.read_bytes().startswith(b"\xef\xbb\xbf"))

            mcp_cfg = json.loads(mcp_p.read_text(encoding="utf-8"))
            srv = mcp_cfg["mcpServers"]["monitor"]
            self.assertEqual(srv["command"], py_with_space)
            self.assertEqual(srv["args"][:2], ["-X", "utf8"])
            self.assertEqual(srv["env"]["PYTHONUTF8"], "1")

            hooks_cfg = json.loads(hooks_p.read_text(encoding="utf-8"))
            pre_cmd = hooks_cfg["context-card-autobind"]["PreInvocation"][0]["command"]
            stop_cmd = hooks_cfg["context-card-autobind"]["Stop"][0]["command"]
            # Must NOT start and end with '"' (which triggers cmd /c outer-quote stripping)
            self.assertTrue(pre_cmd.startswith('"') and not pre_cmd.endswith('"'))
            self.assertEqual(pre_cmd, f'"{py_with_space}" -X utf8 hooks\\pre_invocation.py')
            self.assertEqual(stop_cmd, f'"{py_with_space}" -X utf8 hooks\\stop_hook.py')

            # Refuses Microsoft Store stub
            with self.assertRaises(RuntimeError):
                configure_windows.configure_plugin(
                    root,
                    python_exe=r"C:\Users\dzhan\AppData\Local\Microsoft\WindowsApps\python3.exe",
                    windows=True,
                )

            # Reset restores default POSIX configs
            configure_windows.configure_plugin(root, reset=True)
            mcp_reset = json.loads(mcp_p.read_text(encoding="utf-8"))
            hooks_reset = json.loads(hooks_p.read_text(encoding="utf-8"))
            self.assertEqual(mcp_reset["mcpServers"]["monitor"]["command"], "python3")
            self.assertEqual(
                hooks_reset["context-card-autobind"]["PreInvocation"][0]["command"],
                "python3 ./hooks/pre_invocation.py",
            )


class TestUtf8HooksAndServerSmoke(unittest.TestCase):
    def test_pre_invocation_handles_cjk_utf8_payload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("ANTIGRAVITY_APP_DATA_DIR", "CONTEXT_CARD_DATA_DIR", "PLUGIN_DATA")
            }
            env["HOME"] = str(home)
            env["ANTIGRAVITY_APP_DATA_DIR"] = str(home / ".gemini" / "antigravity")
            payload = {
                "conversationId": "win-cjk-test-1234",
                "invocationNum": 1,
                "initialNumSteps": 0,
                "cwd": r"C:\Users\dzhan\文档\测试项目",
                "workspacePaths": [r"C:\Users\dzhan\文档\测试项目"],
                "lastUserInput": "帮我分析这个中文文件 🚀",
            }
            res = subprocess.run(
                [sys.executable, str(PLUGIN_ROOT / "hooks" / "pre_invocation.py")],
                input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                capture_output=True,
                env=env,
                check=True,
            )
            out = json.loads(res.stdout.decode("utf-8"))
            self.assertIsInstance(out, dict)

    def test_server_uses_core_pid_alive(self) -> None:
        self.assertTrue(server._pid_alive(os.getpid()))
        self.assertFalse(server._pid_alive(-1))

    def test_internal_subprocess_does_not_clobber_server_life(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "runtime_state.db"
            conn = sqlite3.connect(str(db))
            conn.executescript(
                """
                CREATE TABLE server_life (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    pid INTEGER NOT NULL,
                    started_at REAL NOT NULL,
                    unconfirmed_auto_ts REAL NOT NULL DEFAULT 0
                );
                INSERT INTO server_life (id, pid, started_at, unconfirmed_auto_ts)
                VALUES (1, 123456, 1000.0, 0);
                """
            )
            conn.commit()
            conn.close()

            with (
                mock.patch.object(server, "RUNTIME_DB_PATH", db),
                mock.patch.object(server, "_RUNTIME_DB_READY", False),
                mock.patch.dict(os.environ, {"CONTEXT_CARD_INTERNAL_SUBPROCESS": "1"}),
            ):
                server._init_runtime_state()
                server._record_explicit_open("cid-test-1")
                server._record_manual_auto_open()
                server._record_client_heartbeat("client-1", "cid-test-1", "explicit")

            conn2 = sqlite3.connect(str(db))
            row = conn2.execute("SELECT pid FROM server_life WHERE id = 1").fetchone()
            conn2.close()
            self.assertEqual(row[0], 123456)


class TestAgySubscriptionAndWindowsLimits(unittest.TestCase):
    def test_find_agy_bin_discovers_official_windows_localappdata_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            local_app = Path(td) / "AppData" / "Local"
            agy_exe = local_app / "agy" / "bin" / "agy.exe"
            agy_exe.parent.mkdir(parents=True)
            agy_exe.write_bytes(b"MZ")
            if sys.platform != "win32":
                os.chmod(str(agy_exe), 0o755)
            with (
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local_app), "CONTEXT_CARD_AGY_BIN": ""}),
                mock.patch.object(habits.shutil, "which", return_value=None),
            ):
                found = habits.find_agy_bin()
                self.assertEqual(found, str(agy_exe))

    def test_win32_agy_prompt_stays_safely_below_createprocess_limit(self) -> None:
        huge_sys = "S" * 30_000
        huge_usr = "U" * 80_000
        with mock.patch.object(sys, "platform", "win32"):
            prompt = habits._build_agy_combined_prompt(huge_sys, huge_usr)
            self.assertLess(len(prompt), 26_000)

    def test_install_ps1_is_pure_ascii_without_bom(self) -> None:
        raw = (PLUGIN_ROOT / "install.ps1").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "install.ps1 must not have a UTF-8 BOM (breaks irm | iex in PS 5.1)")
        raw.decode("ascii")

    def test_dist_app_html_contains_in_panel_google_onboarding(self) -> None:
        html = (PLUGIN_ROOT / "dist" / "app.html").read_text(encoding="utf-8")
        self.assertIn("app_setup_agy_subscription", html)
        self.assertIn("Install & Sign in with Google", html)
        self.assertIn("Sign in with Google (agy)", html)
        self.assertIn("Open sign-in link", html)

    def test_in_panel_agy_onboarding_already_signed_in_and_cancel(self) -> None:
        saved = (
            habits.DATA_DIR,
            habits.LLM_CONFIG_PATH,
            habits._LLM_CFG_CACHE,
            habits._LLM_CFG_SIG,
        )
        try:
            with tempfile.TemporaryDirectory() as td:
                home = Path(td)
                ddir = home / ".gemini" / "antigravity" / "plugin_data" / "context-card"
                ddir.mkdir(parents=True)
                habits.DATA_DIR = ddir
                habits.LLM_CONFIG_PATH = ddir / "llm_config.json"
                habits._LLM_CFG_CACHE = None
                habits._LLM_CFG_SIG = ""
                habits.cancel_agy_onboarding()

                completed = {"called": False}

                def _on_done() -> None:
                    completed["called"] = True

                with (
                    mock.patch.object(habits, "find_agy_bin", return_value="/fake/agy"),
                    mock.patch.object(habits, "is_agy_signed_in", return_value=True),
                ):
                    habits.start_agy_onboarding_async(on_complete=_on_done)
                    for _ in range(40):
                        st = habits.get_agy_onboarding_state()
                        if st["status"] in ("done", "error"):
                            break
                        import time as _t

                        _t.sleep(0.02)
                    self.assertEqual(habits.get_agy_onboarding_state()["status"], "done")
                    self.assertTrue(completed["called"])
                    cfg = json.loads(habits.LLM_CONFIG_PATH.read_text(encoding="utf-8"))
                    self.assertEqual(cfg.get("provider"), "agy")

                # Cancel resets cleanly to idle
                st_cancel = habits.cancel_agy_onboarding()
                self.assertEqual(st_cancel["status"], "idle")
        finally:
            habits.cancel_agy_onboarding()
            habits.DATA_DIR, habits.LLM_CONFIG_PATH, habits._LLM_CFG_CACHE, habits._LLM_CFG_SIG = saved

    def test_ensure_agy_subscription_default_respects_existing_and_login_status(self) -> None:
        saved = (
            habits.DATA_DIR,
            habits.LLM_CONFIG_PATH,
            habits._LLM_CFG_CACHE,
            habits._LLM_CFG_SIG,
        )
        try:
            with tempfile.TemporaryDirectory() as td:
                home = Path(td)
                ddir = home / ".gemini" / "antigravity" / "plugin_data" / "context-card"
                ddir.mkdir(parents=True)
                habits.DATA_DIR = ddir
                habits.LLM_CONFIG_PATH = ddir / "llm_config.json"
                habits._LLM_CFG_CACHE = None
                habits._LLM_CFG_SIG = ""

                clean_env = {
                    k: v
                    for k, v in os.environ.items()
                    if k
                    not in (
                        "CONTEXT_CARD_PROVIDER",
                        "CONTEXT_CARD_GEMINI_API_KEY",
                        "CONTEXT_CARD_OPENAI_BASE_URL",
                        "CONTEXT_CARD_OPENAI_API_KEY",
                        "GEMINI_API_KEY",
                        "GOOGLE_API_KEY",
                    )
                }
                with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch.object(Path, "home", return_value=home):
                    # 1. Not signed in -> does NOT write config
                    with (
                        mock.patch.object(habits, "find_agy_bin", return_value="/fake/agy"),
                        mock.patch.object(habits, "is_agy_signed_in", return_value=False),
                    ):
                        self.assertEqual(habits.ensure_agy_subscription_default(), "not_signed_in")
                        self.assertFalse(habits.LLM_CONFIG_PATH.exists())

                    # 2. Signed in & no existing config -> configures provider=agy
                    with (
                        mock.patch.object(habits, "find_agy_bin", return_value="/fake/agy"),
                        mock.patch.object(habits, "is_agy_signed_in", return_value=True),
                    ):
                        self.assertEqual(habits.ensure_agy_subscription_default(), "configured_agy")
                        cfg = json.loads(habits.LLM_CONFIG_PATH.read_text(encoding="utf-8"))
                        self.assertEqual(cfg.get("provider"), "agy")

                    # 3. Existing user API key config -> never overwritten
                    habits.LLM_CONFIG_PATH.write_text(
                        json.dumps({"provider": "gemini", "api_key": "AIzaKeepMe"}),
                        encoding="utf-8",
                    )
                    habits._LLM_CFG_CACHE = None
                    with (
                        mock.patch.object(habits, "find_agy_bin", return_value="/fake/agy"),
                        mock.patch.object(habits, "is_agy_signed_in", return_value=True),
                    ):
                        self.assertEqual(habits.ensure_agy_subscription_default(), "kept_existing")
                        cfg2 = json.loads(habits.LLM_CONFIG_PATH.read_text(encoding="utf-8"))
                        self.assertEqual(cfg2.get("api_key"), "AIzaKeepMe")
        finally:
            habits.DATA_DIR, habits.LLM_CONFIG_PATH, habits._LLM_CFG_CACHE, habits._LLM_CFG_SIG = saved


if __name__ == "__main__":
    unittest.main()
