#!/bin/bash
# Switch to Midnight Purple waybar theme
CONFIG_DIR="$HOME/.config/waybar"

# Kill existing waybar
pkill waybar 2>/dev/null

# Copy the config and style
cp "$CONFIG_DIR/configs/[TOP] Midnight Purple" "$CONFIG_DIR/config"
cp "$CONFIG_DIR/style/[Dark] Midnight Purple.css" "$CONFIG_DIR/style.css"

# Restart waybar
waybar &
