#!/usr/bin/env python3
"""Configure Antigravity Context Card `mcp_config.json` & `hooks.json` for Windows.

Windows installations rarely expose a working `python3` binary on PATH (and often
ship the Microsoft Store `WindowsApps\\python3.exe` stub). This script binds the
plugin's MCP server and lifecycle hooks to a verified Python 3.10+ interpreter,
writing clean UTF-8 (without BOM) JSON files safe for Antigravity's Go host and
`cmd /c` hook runner.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent


def is_windows_store_stub(exe_path: str) -> bool:
    norm = exe_path.replace("\\", "/").lower()
    return "/microsoft/windowsapps/" in norm or norm.endswith("/windowsapps/python3.exe") or norm.endswith("/windowsapps/python.exe")


def format_cmd_hook(python_exe: str, rel_script: str, *, windows: bool = True) -> str:
    if not windows:
        return f"{python_exe} ./{rel_script}"
    win_script = rel_script.replace("/", "\\")
    exe_tok = f'"{python_exe}"' if " " in python_exe else python_exe
    # Note: Do NOT quote `win_script` (it has no spaces). Leaving the final char
    # unquoted avoids `cmd /c` stripping the outer quotes around `exe_tok`.
    return f"{exe_tok} -X utf8 {win_script}"


def build_mcp_config(python_exe: str, *, windows: bool = True) -> dict:
    args = ["${PLUGIN_ROOT}/server.py", "--data-dir=${PLUGIN_DATA}"]
    if windows:
        args = ["-X", "utf8", *args]
    return {
        "mcpServers": {
            "monitor": {
                "command": python_exe,
                "args": args,
                "env": {
                    "PYTHONUTF8": "1",
                    "PYTHONIOENCODING": "utf-8",
                },
            }
        }
    }


def build_hooks_config(python_exe: str, *, windows: bool = True) -> dict:
    return {
        "context-card-autobind": {
            "PreInvocation": [
                {
                    "type": "command",
                    "command": format_cmd_hook(python_exe, "hooks/pre_invocation.py", windows=windows),
                    "timeout": 5,
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": format_cmd_hook(python_exe, "hooks/stop_hook.py", windows=windows),
                    "timeout": 5,
                }
            ],
        }
    }


def write_utf8_json(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    # Explicitly write UTF-8 WITHOUT BOM and LF endings for Go/Node JSON parsers
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def configure_plugin(
    plugin_root: Path,
    *,
    python_exe: str | None = None,
    reset: bool = False,
    windows: bool | None = None,
) -> tuple[Path, Path]:
    mcp_path = plugin_root / "mcp_config.json"
    hooks_path = plugin_root / "hooks.json"

    if reset:
        write_utf8_json(mcp_path, build_mcp_config("python3", windows=False))
        write_utf8_json(hooks_path, build_hooks_config("python3", windows=False))
        return (mcp_path, hooks_path)

    is_win = (sys.platform == "win32") if windows is None else bool(windows)
    exe = (python_exe or sys.executable or "").strip()
    if not exe:
        raise RuntimeError("Could not determine Python executable path.")
    if is_win and is_windows_store_stub(exe):
        raise RuntimeError(
            f"Refusing Microsoft Store Python stub: {exe}. Install Python 3.10+ from python.org and re-run."
        )

    write_utf8_json(mcp_path, build_mcp_config(exe, windows=is_win))
    write_utf8_json(hooks_path, build_hooks_config(exe, windows=is_win))
    return (mcp_path, hooks_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Configure Context Card plugin files for Windows Python.")
    parser.add_argument("--python", dest="python_exe", default=None, help="Explicit Python executable path.")
    parser.add_argument("--plugin-root", dest="plugin_root", default=str(PLUGIN_ROOT), help="Plugin root directory.")
    parser.add_argument("--reset", action="store_true", help="Restore default POSIX (`python3`) configs.")
    parser.add_argument(
        "--auto-agy",
        action="store_true",
        help="Auto-enable Gemini subscription (`agy`) auth if `agy` is signed in and no auth config exists yet.",
    )
    args = parser.parse_args(argv)

    if args.auto_agy and not args.reset and args.python_exe is None and args.plugin_root == str(PLUGIN_ROOT):
        if str(PLUGIN_ROOT) not in sys.path:
            sys.path.insert(0, str(PLUGIN_ROOT))
        import habits  # noqa: E402

        status = habits.ensure_agy_subscription_default()
        print(f"AUTO_AGY_STATUS={status}")
        return 0

    if not args.reset and sys.version_info < (3, 10):
        print(
            f"[ERROR] Python 3.10+ is required (current: {sys.version_info.major}.{sys.version_info.minor}).",
            file=sys.stderr,
        )
        return 1

    root = Path(args.plugin_root).expanduser().resolve()
    mcp_path, hooks_path = configure_plugin(root, python_exe=args.python_exe, reset=args.reset)
    if args.reset:
        print(f"[OK] Restored default POSIX configs: {mcp_path}, {hooks_path}")
    else:
        print(f"[OK] Configured Context Card for Python: {args.python_exe or sys.executable}")
        print(f"     Updated: {mcp_path}")
        print(f"     Updated: {hooks_path}")
        if args.auto_agy:
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            import habits  # noqa: E402

            status = habits.ensure_agy_subscription_default()
            if status == "configured_agy":
                print("[OK] Suggested Replies auto-configured to Gemini Subscription (`agy`).")
            elif status == "kept_existing":
                print("[INFO] Kept existing Suggested Replies auth configuration.")
            elif status == "not_signed_in":
                print("[INFO] `agy` CLI installed but not signed in yet; run `agy login` to enable zero-key subscription suggestions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
