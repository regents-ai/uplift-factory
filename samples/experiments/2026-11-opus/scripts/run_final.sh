#!/bin/sh
# Final baseline: two with-Skill repeats of every case, then one without-Skill repeat for
# information, for the named Skills, one attempt at a time. Usage: run_final.sh SLUG...
set -e
cd /tmp/tt-experiment-1114
for slug in "$@"; do
  uv run --frozen --offline --project /tmp/tt-experiment-1114/runner python /tmp/tt-experiment-1114/scripts/baseline.py --slug "$slug" --repeats 2 --arm with-skill > "/tmp/tt-experiment-1114/$slug/measure-final.log" 2>&1
done
for slug in "$@"; do
  uv run --frozen --offline --project /tmp/tt-experiment-1114/runner python /tmp/tt-experiment-1114/scripts/baseline.py --slug "$slug" --repeats 1 --arm without-skill > "/tmp/tt-experiment-1114/$slug/measure-without.log" 2>&1
done
echo "final runs done: $*"
