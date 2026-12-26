#!/usr/bin/env bash
# The old name of compaction-mark.sh, kept for a session started before 1.52.0, whose hooks.json asks the loader for it:
# with no file here the loader would run the last version that has one, and its retired warning (kit-tickets #242).
. "$(dirname "${BASH_SOURCE[0]}")/compaction-mark.sh"
