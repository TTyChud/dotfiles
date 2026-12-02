#!/usr/bin/env bash
# Install the pixel rice on Arch: packages, config files, pixel-settings venv, theme.
# Overwritten files are backed up to ~/.dotfiles-backup/<timestamp>/.
#   ./install.sh            everything
#   ./install.sh --no-pkgs  skip pacman, only copy files and re-apply the theme
set -euo pipefail
cd "$(dirname "$0")"

# home the configs were synced from; absolute paths in them are rewritten to $HOME
SRC_HOME=/home/ark

if [[ ${1-} != --no-pkgs ]]; then
	mapfile -t pkgs < <(grep -vE '^\s*(#|$)' packages.txt)
	sudo pacman -S --needed "${pkgs[@]}"
	# AUR extra (clock on Mod+T); optional
	if command -v paru >/dev/null; then
		paru -S --needed peaclock || true
	elif command -v yay >/dev/null; then
		yay -S --needed peaclock || true
	fi
fi

backup="$HOME/.dotfiles-backup/$(date +%Y%m%d-%H%M%S)"
rsync -a --backup --backup-dir="$backup" home/ "$HOME/"
[[ -d $backup ]] && echo "replaced files backed up to $backup"

if [[ $HOME != "$SRC_HOME" ]]; then
	while read -r path; do
		[[ -z $path || $path == \#* ]] && continue
		[[ -e $HOME/$path ]] || continue
		{ grep -rlIZF "$SRC_HOME" "$HOME/$path" || true; } | xargs -0r sed -i "s|$SRC_HOME|$HOME|g"
	done <paths.txt
fi

chmod +x "$HOME"/.local/bin/pixel-{theme,settings,popup} \
	"$HOME"/.config/waybar/*.sh "$HOME"/.config/waybar/widgets/*.sh "$HOME"/.config/rofi/*.sh

# pixel-settings (and the waybar music widget) run from this venv; PyGObject/pycairo come from pacman
venv="$HOME/.local/share/pixel-settings/venv"
[[ -x $venv/bin/python ]] || python3 -m venv --system-site-packages "$venv"

fc-cache -f "$HOME/.local/share/fonts/pixel" >/dev/null
mkdir -p "$HOME/Pictures/Screenshots"

# regenerate everything pixel-theme owns (cursor, dolphin, wallpaper, bar...) for this machine
"$HOME/.local/bin/pixel-theme"

echo "done. log into a niri session (or run: niri-session); open the control panel with Mod+S or pixel-settings"
