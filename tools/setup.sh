#!/usr/bin/env bash
# One-time setup for the GTA 6 clipper (macOS; also works on Linux).
# Installs ffmpeg (Homebrew) and a private Python environment in .venv next to this file.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

if ! command -v ffmpeg >/dev/null; then
  if command -v brew >/dev/null; then
    echo "Installing ffmpeg with Homebrew..."; brew install ffmpeg
  else
    echo "ffmpeg is missing. Install Homebrew (https://brew.sh), then run: brew install ffmpeg"; exit 1
  fi
fi
command -v python3 >/dev/null || { echo "python3 is missing: brew install python"; exit 1; }

if [ ! -x "$DIR/.venv/bin/python" ]; then
  echo "Creating Python environment in $DIR/.venv ..."
  python3 -m venv "$DIR/.venv"
fi
"$DIR/.venv/bin/python" -m pip install -q --upgrade pip
"$DIR/.venv/bin/python" -m pip install -q --upgrade yt-dlp faster-whisper "opencv-python-headless<5" pillow numpy resemblyzer

"$DIR/.venv/bin/python" - <<'PY'
import shutil, cv2, yt_dlp, faster_whisper, PIL
print("ffmpeg:", shutil.which("ffmpeg"))
print("yt-dlp:", yt_dlp.version.__version__, "| opencv:", cv2.__version__, "| pillow:", PIL.__version__)
print("READY")
PY
