#!/usr/bin/env bash
# Runs the `bzd` CLI bundled in this skill (code in ./bzdcli, entry point ./bzd.py).
#
#   bash scripts/bzd.sh <command> [options]       e.g. bash scripts/bzd.sh search "customer portal" -F json
#   bash scripts/bzd.sh setup [--with-deps]       prepare the environment, install Chromium for SSO,
#                                                 and put a `bzd` command in ~/.local/bin
#   bash scripts/bzd.sh setup --no-browser        same, without Chromium (API client or pasted token only)
#
# Nothing to install by hand: on first use this script prepares a Python environment
# with the CLI's dependencies, then reuses it.
#   * with uv (recommended): `uv run --script bzd.py`, environment cached by uv;
#   * otherwise with python3 >= 3.10: a venv in ~/.local/state/bzdcli/skill-venv.
# Chromium (for the SSO sign-in of `bzd login`) is downloaded on the first browser
# `bzd login` or by `setup`. `--with-deps` also installs its system libraries (sudo),
# needed on a fresh Ubuntu / WSL.
#
# Variables: BZD_PYTHON (interpreter to use without uv), BZD_NO_UV=1 (ignore uv),
#            BZD_BIN_DIR (where `setup` writes the `bzd` command, default ~/.local/bin).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${BZD_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/bzdcli}"
BROWSER_MARK="$STATE/skill-browser-installed"

UV=""
if [ -z "${BZD_NO_UV:-}" ]; then
  UV="$(command -v uv || true)"
  [ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"
  [ -z "$UV" ] && [ -x "$HOME/.cargo/bin/uv" ] && UV="$HOME/.cargo/bin/uv"
fi

find_python() {
  local c
  for c in "${BZD_PYTHON:-}" python3 python3.13 python3.12 python3.11 python3.10 python; do
    [ -n "$c" ] || continue
    if command -v "$c" >/dev/null 2>&1 &&
       "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

# Prepare (if needed) the fallback venv and install the dependencies.
venv_python() {
  local venv="$STATE/skill-venv" req="$DIR/requirements.txt" py stamp
  stamp="$(cksum <"$req")"
  if [ ! -x "$venv/bin/python" ] || [ "$(cat "$venv/.requirements" 2>/dev/null)" != "$stamp" ]; then
    if ! py="$(find_python)"; then
      cat >&2 <<'MSG'
bzd: uv or python3 >= 3.10 is needed to run the CLI. The simplest:
  curl -LsSf https://astral.sh/uv/install.sh | sh
MSG
      exit 127
    fi
    echo "bzd: preparing the Python environment (first run)..." >&2
    mkdir -p "$STATE"
    if ! "$py" -m venv "$venv" >&2; then
      echo "bzd: cannot create the venv. On Ubuntu: sudo apt install python3-venv (or install uv)." >&2
      exit 127
    fi
    "$venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$req" >&2
    printf '%s' "$stamp" >"$venv/.requirements"
  fi
  printf '%s\n' "$venv/bin/python"
}

run() {
  if [ -n "$UV" ]; then
    "$UV" run --quiet --script "$DIR/bzd.py" "$@"
  else
    "$(venv_python)" "$DIR/bzd.py" "$@"
  fi
}

install_browser() {
  echo "bzd: installing Chromium for the SSO sign-in..." >&2
  run _install-browser "$@" >&2
  mkdir -p "$STATE" && touch "$BROWSER_MARK"
}

# Find the `bzd` command (skipping -P/--profile) to install Chromium before `login`.
cmd=""
args=("$@")
i=0
while [ $i -lt ${#args[@]} ]; do
  case "${args[$i]}" in
    -P|--profile) i=$((i + 2)) ;;
    -*) i=$((i + 1)) ;;
    *) cmd="${args[$i]}"; break ;;
  esac
done

if [ "$cmd" = "setup" ] && [ "${1:-}" = "setup" ]; then
  shift
  run --version >&2
  if [ "${1:-}" = "--no-browser" ]; then
    shift
  else
    install_browser "$@"
  fi
  bin="${BZD_BIN_DIR:-$HOME/.local/bin}"
  mkdir -p "$bin"
  if [ -e "$bin/bzd" ] && ! grep -q "bzd.sh" "$bin/bzd" 2>/dev/null; then
    echo "bzd: $bin/bzd already exists (another installation); left unchanged." >&2
  else
    printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$DIR/bzd.sh" >"$bin/bzd"
    chmod +x "$bin/bzd"
    echo "bzd: command installed: $bin/bzd" >&2
    case ":$PATH:" in *":$bin:"*) ;; *) echo "bzd: add $bin to your PATH to call 'bzd' directly." >&2 ;; esac
  fi
  echo "bzd: ready. Next steps (by the user): bzd configure --instance <tenant>, then bzd login." >&2
  exit 0
fi

# `bzd login` uses the browser unless -m client|token is given.
login_needs_browser() {
  local a prev=""
  for a in "$@"; do
    case "$prev|$a" in
      -m\|client|-m\|token|--method\|client|--method\|token|*\|--method=client|*\|--method=token) return 1 ;;
    esac
    prev="$a"
  done
  # Default method of the profile: checked by the CLI itself.
  run configure --show 2>/dev/null | grep -q '"auth_method": "browser"'
}

if [ "$cmd" = "login" ] && [ ! -e "$BROWSER_MARK" ] && [ -z "${BZD_BROWSER_PATH:-}${BZD_BROWSER_CHANNEL:-}" ] &&
   login_needs_browser "$@"; then
  install_browser || echo "bzd: Chromium not installed; 'bzd login -m client' or '-m token' still work." >&2
fi

if [ -n "$UV" ]; then
  exec "$UV" run --quiet --script "$DIR/bzd.py" "$@"
fi
exec "$(venv_python)" "$DIR/bzd.py" "$@"
