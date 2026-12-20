#!/bin/sh
# Install lamarin as a global command.
#
#   curl -fsSL https://raw.githubusercontent.com/lamarindev/lamarin/main/install.sh | sh
#
# Tries uv, then pipx, then pip --user. Set LAMARIN_REF to install another
# branch or tag, for example LAMARIN_REF=dev.
set -eu

REPO="https://github.com/lamarindev/lamarin"

say() { printf '%s\n' "$*"; }
die() { printf 'failed: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null 2>&1 || die "git is missing. Install git first."

# A tag is a version someone tested. main is the tip and can be half done.
if [ -z "${LAMARIN_REF:-}" ]; then
  LAMARIN_REF="$(git ls-remote --tags --refs "${REPO}.git" 'v*' 2>/dev/null \
    | awk '{print $2}' | sed 's#refs/tags/##' | sort -V | tail -n 1)"
fi
if [ -n "${LAMARIN_REF:-}" ]; then
  REF="$LAMARIN_REF"
  say "installing ${REF} ..."
else
  REF="main"
  say "no release tag found, installing main ..."
fi
SRC="git+${REPO}@${REF}"

if command -v uv >/dev/null 2>&1; then
  say "installing with uv ..."
  uv tool install --force "$SRC" || die "uv tool install failed"
  BIN_DIR="$(uv tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")"
elif command -v pipx >/dev/null 2>&1; then
  say "installing with pipx ..."
  pipx install --force "$SRC" || die "pipx install failed"
  BIN_DIR="$HOME/.local/bin"
elif command -v python3 >/dev/null 2>&1; then
  say "uv and pipx not found, using pip --user ..."
  python3 -m pip install --user --upgrade "$SRC" || die "pip install failed"
  BIN_DIR="$(python3 -m site --user-base)/bin"
else
  die "need uv, pipx, or python3"
fi

chmod +x "$BIN_DIR/lamarin" 2>/dev/null || true
[ -x "$BIN_DIR/lamarin" ] || die "binary not found in $BIN_DIR after install"

say ""
say "lamarin installed at $BIN_DIR/lamarin"

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    say ""
    say "$BIN_DIR is not on PATH. Add it to ~/.profile:"
    say "  export PATH=\"$BIN_DIR:\$PATH\""
    say "then open a new terminal."
    ;;
esac

say ""
say "next steps:"
say "  lamarin init              fill in your profile and CV path"
say "  lamarin login kalibrr     log in by hand, the session is kept"
say "  lamarin                   open the TUI"
