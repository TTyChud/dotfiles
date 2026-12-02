import os
import sys

# The launcher preloads gtk4-layer-shell for this process only; the dynamic loader has
# already used it. Children (pixel-theme -> waybar, kitty, ...) must not inherit it:
# GTK3 waybar with GTK4 preloaded breaks ("cannot register existing type 'GdkDisplay'").
_GTK4_LS = "/usr/lib/libgtk4-layer-shell.so"
_rest = [p for p in os.environ.get("LD_PRELOAD", "").split(":") if p and p != _GTK4_LS]
if _rest:
    os.environ["LD_PRELOAD"] = ":".join(_rest)
else:
    os.environ.pop("LD_PRELOAD", None)

from .app import main

sys.exit(main())
