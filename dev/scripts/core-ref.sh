#!/bin/sh
set -eu
root=$(dirname "$0")/..
own="$root/core-refs/$1"
if [ -f "$own" ]; then file="$own"; else file="$root/core.ref"; fi
tr -d '[:space:]' < "$file"
