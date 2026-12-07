#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$DESKTOP_DIR"

PYTHON_BIN="$(command -v python3 || echo /usr/bin/python3)"
TARGET_FILE="$DESKTOP_DIR/Riffle.desktop"

cat > "$TARGET_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Riffle
Comment=Search music tags, stage crates, and build cross-device playlists
Exec=$PYTHON_BIN -B "$APP_DIR/main.py"
Icon=$APP_DIR/assets/Riffle_Icon.png
Path=$APP_DIR
Terminal=false
StartupNotify=true
Categories=AudioVideo;Audio;
EOF

chmod +x "$TARGET_FILE"
echo "Installed desktop launcher: $TARGET_FILE"
