#!/usr/bin/env bash
# Started by the GhostScan tile in APPLaunch (Terminal=true).
# No sudo here: a Terminal=true entry plus sudo breaks the launch on APPLaunch.
export PYTHONPATH=/opt/ghostscan
export TERM="${TERM:-vt100}"
cd "$HOME" 2>/dev/null || true
python3 -m ghostscan "$@"
rc=$?
if [ $rc -ne 0 ]; then
  echo
  echo "GhostScan exited with error $rc. Hold Esc to close."
  sleep 8
fi
exit $rc
