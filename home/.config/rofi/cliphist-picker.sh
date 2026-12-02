#!/bin/sh
# rofi script-mode clipboard picker with image thumbnails.
# Menu mode (ROFI_RETV=0): print history rows, image rows carry thumbnails.
# Select mode (ROFI_RETV=1): $ROFI_INFO is "<id> <mime|text>", restore it.
# Invoked as: rofi -show images -modi "images:/home/ark/.config/rofi/cliphist-picker.sh --images" -i
#
# rofi draws nothing until the menu pass exits, so it must not fork per history row:
# parsing, pruning and row output are single awk passes, and only missing thumbnails
# spawn ffmpeg (in parallel).

CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/rofi-cliphist-thumbs"

IMAGES=0
[ "$1" = "--images" ] && IMAGES=1

if [ "${ROFI_RETV:-0}" = 1 ] && [ -n "$ROFI_INFO" ]; then
    id=${ROFI_INFO%% *}
    mime=${ROFI_INFO#* }
    case "$id" in
        ''|*[!0-9]*) exit 1 ;;
    esac
    if [ "$mime" != "text" ]; then
        cliphist decode "$id" | wl-copy --type "$mime"
    else
        cliphist decode "$id" | wl-copy
    fi
    exit 0
fi
# ROFI_RETV=2: accept with nothing selected (filter matched no row). Printing rows here
# would re-open the grid, so close instead.
[ "${ROFI_RETV:-0}" = 2 ] && exit 0

mkdir -p "$CACHE" 2>/dev/null || exit 1

LIST=$(cliphist list 2>/dev/null) || exit 0
[ -n "$LIST" ] || exit 0

if [ "$IMAGES" = 1 ]; then
    # Aspect-preserving, unpadded: rofi fits the image to the tile, so wide screenshots
    # use the full tile width instead of shrinking inside a black square.
    SUFFIX=.grid.png
    SCALE='scale=320:320:force_original_aspect_ratio=decrease'
else
    SUFFIX=.png
    SCALE='scale=128:128:force_original_aspect_ratio=decrease'
fi

# One awk pass over the cached thumbnail names and the history.
#   need:  ids of thumbnailable images with no cached thumbnail
#   prune: cached thumbnails whose history id is gone
#   menu:  rofi rows
# Images are entries whose preview names png/jpeg/gif/webp/bmp and are <= 25 MiB.
scan() {
    ls -1 "$CACHE" | CLIP_LIST="$LIST" awk -v phase="$1" -v images="$IMAGES" -v cache="$CACHE" -v suffix="$SUFFIX" '
        $0 != "" { have[$0] = 1 }
        END {
            n = split(ENVIRON["CLIP_LIST"], lines, "\n")
            for (i = 1; i <= n; i++) row(lines[i])
            if (phase == "prune")
                for (f in have) {
                    split(f, part, ".")
                    if (!(part[1] in ids)) print cache "/" f
                }
            if (phase == "menu" && images && !rows) printf "No images in history%cinfo\037none text\n", 0
        }
        function row(line,    tab, id, preview, p, big, fmt, mime, thumb, caption, dims) {
            tab = index(line, "\t")
            id = substr(line, 1, tab - 1)
            if (tab == 0 || id !~ /^[0-9]+$/) return
            ids[id] = 1
            preview = substr(line, tab + 1)
            mime = ""
            if (index(preview, "binary data")) {
                p = tolower(preview)
                big = (p ~ / gib /)
                if (match(p, /[0-9.]+ mib /) && int(substr(p, RSTART, RLENGTH)) > 25) big = 1
                if (!big && match(p, /png|jpe?g|gif|webp|bmp/)) {
                    fmt = substr(p, RSTART, RLENGTH)
                    mime = (fmt ~ /^jpe?g$/) ? "image/jpeg" : "image/" fmt
                }
            }
            if (phase == "need") {
                if (mime != "" && !((id suffix) in have)) print id
            } else if (phase == "menu") {
                if (mime != "" && (id suffix) in have) {
                    thumb = cache "/" id suffix
                    # rofi splits row-option pairs on 0x1f only: a NUL after the first
                    # option swallows the rest of the row, so `info` never arrives.
                    if (images) {
                        # Tile caption "PNG · 818×161 · 10 KiB": shown under the thumbnail
                        # and what the search box filters on.
                        caption = toupper(fmt)
                        if (match(preview, /[0-9]+x[0-9]+/)) {
                            dims = substr(preview, RSTART, RLENGTH)
                            sub(/x/, "×", dims)
                            caption = caption " · " dims
                        }
                        if (match(preview, /[0-9.]+ [KMG]?i?B /))
                            caption = caption " · " substr(preview, RSTART, RLENGTH - 1)
                        printf "%s%cicon\037%s\037info\037%s %s\n", caption, 0, thumb, id, mime
                    }
                    else printf "%s%cinfo\037%s %s\037icon\037%s\n", preview, 0, id, mime, thumb
                    rows++
                } else if (!images) {
                    printf "%s%cinfo\037%s text\n", preview, 0, id
                    rows++
                }
            }
        }
    '
}

# Thumbnails are written to a dotfile and renamed, so a failed or interrupted ffmpeg
# never leaves a truncated thumbnail behind (ls -1 skips dotfiles).
scan need | xargs -r -P "$(nproc)" -I '{}' sh -c '
    tmp="$2/.tmp-$$-$1.png"
    if cliphist decode "$1" 2>/dev/null | ffmpeg -nostdin -y -v error -i - -frames:v 1 -vf "$3" "$tmp" 2>/dev/null && [ -s "$tmp" ]; then
        mv -f "$tmp" "$2/$1$4"
    else
        rm -f "$tmp"
    fi
' sh '{}' "$CACHE" "$SCALE" "$SUFFIX"

scan prune | xargs -r -d '\n' rm -f
scan menu
