#!/usr/bin/env bash
# Copy the live rice from $HOME into home/ (run after changing your setup, then commit).
set -euo pipefail
cd "$(dirname "$0")"

excludes=(--exclude='*.bak' --exclude='*.bak.*' --exclude='*.bak-*' --exclude='__pycache__'
	--exclude='fish_variables')

while read -r path; do
	[[ -z $path || $path == \#* ]] && continue
	src="$HOME/$path"
	dst="home/$path"
	if [[ ! -e $src ]]; then
		echo "skip (missing): $path" >&2
		continue
	fi
	mkdir -p "$(dirname "$dst")"
	if [[ -d $src ]]; then
		rsync -a --delete --delete-excluded "${excludes[@]}" "$src/" "$dst/"
	else
		rsync -a "$src" "$dst"
	fi
done <paths.txt

echo "synced into home/; review with: git status"
