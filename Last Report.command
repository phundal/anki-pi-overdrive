#!/bin/bash
set -eu
cd "$(dirname "$0")"
shopt -s nullglob
files=(logs/drive-*.csv)
if [ "${#files[@]}" -eq 0 ]; then
    echo "No drive tests yet. Run Trackside.command and complete a hardware trial."
else
    last="${files[${#files[@]}-1]}"
    echo "$last"
    /bin/bash ./Trackside.command --report "$last"
fi
if [ -t 0 ]; then
    read -r -p "Press Return to close." reply
fi
