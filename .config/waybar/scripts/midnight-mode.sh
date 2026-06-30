#!/bin/bash
# Toggle between dark (Midnight Purple) and light mode
CONFIG_DIR="$HOME/.config/waybar"
MODE_FILE="/tmp/midnight-mode"

if [ -f "$MODE_FILE" ]; then
  # Switch to midnight purple
  cp "$CONFIG_DIR/style/[Dark] Midnight Purple.css" "$CONFIG_DIR/style.css"
  pkill -SIGUSR2 waybar
  rm "$MODE_FILE"
  notify-send "Waybar Theme" "Midnight Purple"
else
  # Switch to a light style
  if [ -f "$CONFIG_DIR/style/[Catppuccin] Latte.css" ]; then
    cp "$CONFIG_DIR/style/[Catppuccin] Latte.css" "$CONFIG_DIR/style.css"
  fi
  pkill -SIGUSR2 waybar
  touch "$MODE_FILE"
  notify-send "Waybar Theme" "Light Mode"
fi
