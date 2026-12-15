#!/bin/sh
# Run from a checkout containing the baseline commit. Replay runs upstream tests.
set -eu
exec python3 "$(dirname "$0")/run.py" "$@"
