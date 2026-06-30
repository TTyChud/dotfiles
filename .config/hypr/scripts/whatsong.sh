#!/usr/bin/env bash
# ~/.config/hypr/scripts/whatsong.sh - Lockscreen version
# Compact output for hyprlock, updates fast

MAX_LEN=45    # shorter for lockscreen
FORMAT="♪ %s" # compact with music note
NO_MUSIC="♪ nothing playing"

truncate() {
  local str="$1" len="$2"
  if ((${#str} > len)); then
    printf '%s…' "${str:0:len-3}"
  else
    printf '%s' "$str"
  fi
}

# Try players in priority order (fastest first)
candidates=(
  "firefox"
  "brave"
  "brave-browser"
  spotify
  spotifyd
  ncspot
  "chromium"
  "Google Chrome"
  mpv
  vesktop
)

for player in "${candidates[@]}"; do
  if playerctl --player="$player" status 2>/dev/null | grep -q Playing; then
    # Get metadata
    artist=$(playerctl --player="$player" metadata artist 2>/dev/null | head -1)
    title=$(playerctl --player="$player" metadata title 2>/dev/null | head -1)

    # Clean title
    title=${title#* - }
    title=${title/ - Topic/}
    title=${title/ - YouTube/}

    if [[ -n $title ]]; then
      song="${artist:+$artist - }$title"
      printf '%s\n' "$(truncate "$song" "$MAX_LEN")"
      exit 0
    fi
  fi
done

echo "$NO_MUSIC"
