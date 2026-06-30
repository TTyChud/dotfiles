#!/bin/bash
# Cycle through available waybar themes
CONFIG_DIR="$HOME/.config/waybar"
CONFIGS=("$CONFIG_DIR/configs"/*)
STYLES=("$CONFIG_DIR/style"/*.css)

CURRENT_CONFIG=$(readlink -f "$CONFIG_DIR/config" 2>/dev/null || echo "")
CURRENT_STYLE=$(readlink -f "$CONFIG_DIR/style.css" 2>/dev/null || echo "")

# Find current index
CONFIG_IDX=0
for i in "${!CONFIGS[@]}"; do
  if [[ "${CONFIGS[$i]}" == "$CURRENT_CONFIG" ]]; then
    CONFIG_IDX=$i
    break
  fi
done

STYLE_IDX=0
for i in "${!STYLES[@]}"; do
  if [[ "${STYLES[$i]}" == "$CURRENT_STYLE" ]]; then
    STYLE_IDX=$i
    break
  fi
done

# Cycle to next
NEXT_CONFIG_IDX=$(( (CONFIG_IDX + 1) % ${#CONFIGS[@]} ))
NEXT_STYLE_IDX=$(( (STYLE_IDX + 1) % ${#STYLES[@]} ))

pkill waybar 2>/dev/null
cp "${CONFIGS[$NEXT_CONFIG_IDX]}" "$CONFIG_DIR/config"
cp "${STYLES[$NEXT_STYLE_IDX]}" "$CONFIG_DIR/style.css"
waybar &
