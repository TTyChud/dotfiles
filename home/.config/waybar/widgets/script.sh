#!/bin/sh
# Desktop widget showing the output of your own command (custom module, interval exec).
# usage: script.sh TITLE COLS DIM TEXT COMMAND
# The command runs through sh; its first 12 lines are shown as plain text under the title.
title=$1 cols=$2 dim=$3 text=$4 cmd=$5
out=$(timeout 10 sh -c "$cmd" 2>&1 | head -n 12)
printf '%s' "$out" | LC_ALL=C.UTF-8 gawk -v title="$title" -v cols="$cols" -v dim="$dim" -v text="$text" '
function esc(s) {
    gsub(/&/, "\\&amp;", s); gsub(/</, "\\&lt;", s); gsub(/>/, "\\&gt;", s)
    gsub(/\\/, "\\\\\\\\", s); gsub(/"/, "\\\"", s); gsub(/\t/, "    ", s); gsub(/\r/, "", s)
    gsub(/\033\[[0-9;]*[A-Za-z]/, "", s)
    return s
}
{ line = $0; if (length(line) > cols) line = substr(line, 1, cols - 1) "…"; body = body (NR > 1 ? "\\n" : "") esc(line) }
END {
    printf "{\"text\":\"<span color=\x27%s\x27>%s</span>\\n<span color=\x27%s\x27>%s</span>\",\"class\":\"script\"}\n", dim, esc(title), text, (body == "" ? "—" : body)
}'
