#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/Shawn1565/antigravity-context-card.git"
AGY_INSTALL_URL="https://antigravity.google/cli/install.sh"
PLUGIN_DIR="${HOME}/.gemini/config/plugins/context-card"
INSTALL_CLI=0
NO_AGY=0
CLI_ARGS=()

for arg in "$@"; do
  case "$arg" in
    --cli)
      INSTALL_CLI=1
      ;;
    --no-agy)
      NO_AGY=1
      ;;
    *)
      CLI_ARGS+=("$arg")
      ;;
  esac
done

echo "==> Installing Antigravity Context Card into ${PLUGIN_DIR}"

if ! command -v git >/dev/null 2>&1; then
  echo "[ERROR] git is required. Please install git and re-run." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 (3.10+) is required. Please install Python 3.10+ and re-run." >&2
  exit 1
fi

mkdir -p "$(dirname "${PLUGIN_DIR}")"

if [ -d "${PLUGIN_DIR}/.git" ]; then
  echo "==> Existing installation found; updating via git pull --ff-only..."
  git -C "${PLUGIN_DIR}" pull --ff-only
elif [ -e "${PLUGIN_DIR}" ]; then
  echo "[ERROR] ${PLUGIN_DIR} already exists and is not a git repo. Move or remove it first." >&2
  exit 1
else
  git clone "${REPO_URL}" "${PLUGIN_DIR}"
fi

chmod +x \
  "${PLUGIN_DIR}/server.py" \
  "${PLUGIN_DIR}/cli_statusline.py" \
  "${PLUGIN_DIR}/cli_setup.py" \
  "${PLUGIN_DIR}/configure_windows.py" \
  "${PLUGIN_DIR}/tmux_fill.py" \
  "${PLUGIN_DIR}/hooks/pre_invocation.py" \
  "${PLUGIN_DIR}/hooks/stop_hook.py" 2>/dev/null || true

if python3 -c "import mcp" >/dev/null 2>&1; then
  echo "==> Python MCP SDK already installed."
else
  echo "==> Installing Python MCP SDK (mcp>=1.2.0) for Desktop/IDE side panel..."
  if python3 -m pip install --user "mcp>=1.2.0" >/dev/null 2>&1; then
    echo "==> Installed mcp>=1.2.0."
  else
    echo "[WARN] Could not auto-install 'mcp>=1.2.0' (e.g., PEP 668 externally-managed Python)."
    echo "       For Desktop/IDE side panel, install it manually:"
    echo "         pip install \"mcp>=1.2.0\"   # or: pip install --user --break-system-packages \"mcp>=1.2.0\""
    echo "       (Antigravity CLI statusLine works with pure stdlib and does not need mcp.)"
  fi
fi

find_agy_bin() {
  if command -v agy >/dev/null 2>&1; then
    command -v agy
    return 0
  fi
  for cand in "${HOME}/.local/bin/agy" "/usr/local/bin/agy" "/opt/homebrew/bin/agy" "${HOME}/bin/agy"; do
    if [ -x "${cand}" ]; then
      echo "${cand}"
      return 0
    fi
  done
  return 1
}

AGY_BIN=""
AGY_SIGNED_IN=0
if [ "${NO_AGY}" -eq 0 ]; then
  if AGY_BIN="$(find_agy_bin)"; then
    echo "==> Antigravity CLI (agy) already installed: ${AGY_BIN}"
  else
    echo "==> Installing Antigravity CLI (agy) for zero-key Gemini subscription Suggested Replies..."
    if command -v curl >/dev/null 2>&1 && curl -fsSL "${AGY_INSTALL_URL}" | bash; then
      AGY_BIN="$(find_agy_bin || true)"
    else
      echo "[WARN] Could not auto-install Antigravity CLI (agy). Context monitoring still works 100% offline."
    fi
  fi

  if [ -n "${AGY_BIN}" ]; then
    if "${AGY_BIN}" login --status >/dev/null 2>&1; then
      echo "==> Antigravity CLI (agy) is already signed in."
      AGY_SIGNED_IN=1
    elif [ -t 0 ] && [ -t 1 ] && [ "${CONTEXT_CARD_NONINTERACTIVE:-0}" != "1" ]; then
      echo "==> Opening Google OAuth sign-in (agy login)..."
      if "${AGY_BIN}" login; then
        if "${AGY_BIN}" login --status >/dev/null 2>&1; then
          AGY_SIGNED_IN=1
        fi
      fi
    else
      echo "==> Run '${AGY_BIN} login' once in your terminal to enable Google subscription Suggested Replies."
    fi
  fi

  if [ "${AGY_SIGNED_IN}" -eq 1 ]; then
    AUTO_RES="$(python3 "${PLUGIN_DIR}/configure_windows.py" --auto-agy 2>/dev/null || true)"
    case "${AUTO_RES}" in
      *configured_agy*)
        echo "==> Suggested Replies auto-configured to Gemini Subscription (agy)."
        ;;
    esac
  fi
fi

if [ "${INSTALL_CLI}" -eq 1 ]; then
  echo "==> Configuring Antigravity CLI statusLine & tmux bindings..."
  python3 "${PLUGIN_DIR}/cli_setup.py" install "${CLI_ARGS[@]}"
fi

echo ""
echo "[OK] Antigravity Context Card is installed at ${PLUGIN_DIR}"
echo "  • Desktop 2.0 / IDE: Restart Antigravity, open a chat or click '+ -> Context' in the right side panel."
if [ "${AGY_SIGNED_IN}" -eq 1 ]; then
  echo "  • Suggested Replies: Ready via your Google subscription (agy) — zero API key needed."
elif [ -n "${AGY_BIN}" ]; then
  echo "  • Suggested Replies: Run '${AGY_BIN} login' once, then click 'Use Subscription (agy)' in the panel."
fi
if [ "${INSTALL_CLI}" -eq 0 ]; then
  echo "  • Antigravity CLI (agy) & tmux (optional):"
  echo "      python3 ${PLUGIN_DIR}/cli_setup.py install"
fi
