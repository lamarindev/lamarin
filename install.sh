#!/bin/sh
# Pasang lamarin sebagai perintah global.
#
#   curl -fsSL https://raw.githubusercontent.com/lamarindev/lamarin/main/install.sh | sh
#
# Urutan pilihan: uv, lalu pipx, lalu pip --user. Set LAMARIN_REF untuk memakai
# branch atau tag lain, misal LAMARIN_REF=dev.
set -eu

REPO="https://github.com/lamarindev/lamarin"
REF="${LAMARIN_REF:-main}"
SRC="git+${REPO}@${REF}"

say() { printf '%s\n' "$*"; }
die() { printf 'gagal: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null 2>&1 || die "git belum ada. Pasang git dulu."

if command -v uv >/dev/null 2>&1; then
  say "memasang lewat uv ..."
  uv tool install --force "$SRC" || die "uv tool install gagal"
  BIN_DIR="$(uv tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")"
elif command -v pipx >/dev/null 2>&1; then
  say "memasang lewat pipx ..."
  pipx install --force "$SRC" || die "pipx install gagal"
  BIN_DIR="$HOME/.local/bin"
elif command -v python3 >/dev/null 2>&1; then
  say "uv dan pipx tidak ada, memakai pip --user ..."
  python3 -m pip install --user --upgrade "$SRC" || die "pip install gagal"
  BIN_DIR="$(python3 -m site --user-base)/bin"
else
  die "butuh uv, pipx, atau python3"
fi

chmod +x "$BIN_DIR/lamarin" 2>/dev/null || true
[ -x "$BIN_DIR/lamarin" ] || die "binary tidak ditemukan di $BIN_DIR setelah instalasi"

say ""
say "lamarin terpasang di $BIN_DIR/lamarin"

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    say ""
    say "$BIN_DIR belum ada di PATH. Tambahkan ke ~/.profile:"
    say "  export PATH=\"$BIN_DIR:\$PATH\""
    say "lalu buka terminal baru."
    ;;
esac

say ""
say "langkah berikutnya:"
say "  lamarin init              isi profil dan path CV"
say "  lamarin login kalibrr     login manual, sesi disimpan"
say "  lamarin                   buka TUI"
