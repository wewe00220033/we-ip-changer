#!/bin/bash
# Gradle, and again after a pause when a server of libraries refuses (429) or does not answer.
# Everything else that goes wrong fails at once. The output is also kept in build.log.
set -o pipefail
for pause in 30 60 120 180 240 0; do
  gradle --no-daemon "$@" 2>&1 | tee build.log && exit 0
  grep -qE "Could not (GET|HEAD) " build.log && [ "$pause" -gt 0 ] || exit 1
  echo "::notice title=again::a server of libraries refused, next try in $pause seconds"
  sleep "$pause"
done
