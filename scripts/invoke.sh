#!/bin/sh
set -eu
# Desktop hosts may start without the Homebrew shell profile.
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
export PATH
if command -v python3.12 >/dev/null 2>&1; then
    python=python3.12
elif command -v python3 >/dev/null 2>&1; then
    python=python3
else
    echo '需要 Python 3.12 和 FFmpeg，可用 brew install python@3.12 ffmpeg' >&2
    exit 1
fi
exec "$python" -B -X utf8 "$(dirname "$0")/mac.py" "$@"
