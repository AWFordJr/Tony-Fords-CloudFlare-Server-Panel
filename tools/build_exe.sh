#!/usr/bin/env bash
# Cross-builds the Windows .exe on Linux with Wine + Windows Python + PyInstaller (all free).
# Toolchain lives in ../_toolchain/winpy312 (see ../_toolchain/README-toolchain.txt).
#   ./tools/build_exe.sh            -> TonyFords-CloudFlareServerPanel-<ver>-DRAFT.exe  (preview)
#   ./tools/build_exe.sh --release  -> refuses while the agreement is still a DRAFT
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TOOL="$HERE/../_toolchain/winpy312"
export WINEDEBUG=-all WINEPREFIX="${WINEPREFIX:-$HOME/.wine-apps}"
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/cfpanel/__init__.py")
DRAFT=$(sed -n 's/^AGREEMENT_IS_DRAFT = \(.*\)/\1/p' "$HERE/cfpanel/agreement.py")
NAME="TonyFords-CloudFlareServerPanel-$VER"
if [ "${1:-}" = "--release" ]; then
  if [ "$DRAFT" != "False" ]; then echo "REFUSING: agreement is still a DRAFT. Tony must approve the wording first."; exit 2; fi
else
  NAME="$NAME-DRAFT"
fi
OUT="$HERE/release"; WORK="$HERE/../_toolchain/pyi-work-cfpanel"
mkdir -p "$OUT" "$WORK"
if [ -e "$OUT/$NAME.exe" ]; then            # never overwrite an old build: keep it with a time stamp
  STAMP=$(date +%Y%m%d-%H%M%S)
  mv "$OUT/$NAME.exe" "$OUT/$NAME.exe.old-$STAMP"
  [ -e "$OUT/$NAME.exe.sha256" ] && mv "$OUT/$NAME.exe.sha256" "$OUT/$NAME.exe.sha256.old-$STAMP"
fi
cd "$HERE"
wine "$TOOL/python.exe" -m PyInstaller --noconfirm --clean --onefile --noconsole \
  --name "$NAME" --icon "$(winepath -w "$HERE/assets/app.ico")" \
  --distpath "$OUT" --workpath "$WORK" --specpath "$WORK" \
  --add-data "$HERE/assets;assets" --add-data "$HERE/CREDITS.txt;." --add-data "$HERE/LICENSE.txt;." \
  --hidden-import tkinter --hidden-import PIL._tkinter_finder --hidden-import pystray._win32 \
  --hidden-import psutil --hidden-import certifi --collect-data certifi \
  --exclude-module yt_dlp --exclude-module pytest --exclude-module numpy --exclude-module docx \
  --exclude-module reportlab --exclude-module pypdf --exclude-module lxml --exclude-module requests \
  --exclude-module Cryptodome --exclude-module websockets --exclude-module mutagen --exclude-module brotli \
  run_app.py
ls -la "$OUT/$NAME.exe"
( cd "$OUT" && sha256sum "$NAME.exe" > "$NAME.exe.sha256" && cat "$NAME.exe.sha256" )
