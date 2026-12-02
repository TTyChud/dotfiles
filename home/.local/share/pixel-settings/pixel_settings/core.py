"""Settings state shared by every page: the settings dict, the palette and the apply queue.

pixel-theme (~/.local/bin/pixel-theme) stays the single source of truth: defaults, presets,
palette maths and every generated file live there. Pages edit `ctx.settings`, then call
`ctx.apply(targets)`, which saves settings.json and runs pixel-theme for those targets.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from gi.repository import Gio, GLib

THEME_BIN = Path.home() / ".local/bin/pixel-theme"


def _load_theme():
    loader = importlib.machinery.SourceFileLoader("pixel_theme", str(THEME_BIN))
    spec = importlib.util.spec_from_loader("pixel_theme", loader)
    mod = importlib.util.module_from_spec(spec)
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in ~/.local/bin
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    return mod


theme = _load_theme()


def which(name):
    return shutil.which(name) is not None


def run_out(argv, timeout=3):
    """Run a short command and return its stdout ("" on any failure)."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def spawn(*argv):
    """Start a program detached from the settings window (it outlives it)."""
    if not argv or not which(os.path.expanduser(argv[0])):
        return False
    subprocess.Popen([os.path.expanduser(a) for a in argv], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def niri_json(*what):
    out = run_out(["niri", "msg", "-j", *what])
    try:
        return json.loads(out) if out else None
    except ValueError:
        return None


class Ctx:
    """Handed to every page's build(ctx)."""

    def __init__(self):
        self.window = None
        self.settings = theme.load_settings()
        self.palette = self._read_palette()
        self._palette_cbs = []
        self._busy_cbs = []
        self._pending = set()
        self._timer = 0
        self._proc = None

    # ── palette ──
    def _read_palette(self):
        try:
            return json.loads(theme.PALETTE.read_text())
        except (OSError, ValueError):
            s = self.settings
            p, _ = theme.palette(theme.accent_hex(s["accent"]), float(s["tint"]), float(s["lift"]))
            return {k: theme.hexc(v) for k, v in p.items()}

    def color(self, key, alpha=1.0):
        """Palette colour as an (r, g, b, a) tuple of floats for cairo."""
        h = self.palette.get(key, "#ff00ff").lstrip("#")
        return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)) + (alpha,)

    def on_palette(self, cb):
        """cb() runs after the palette (or the shell font) changed."""
        self._palette_cbs.append(cb)

    def on_busy(self, cb):
        """cb(bool) runs when pixel-theme starts/stops."""
        self._busy_cbs.append(cb)

    def preview_palette(self):
        """Recompute the palette from the in-memory settings now (before pixel-theme finishes)."""
        s = self.settings
        p, _ = theme.palette(theme.accent_hex(s["accent"]), float(s["tint"]), float(s["lift"]))
        self.palette = {k: theme.hexc(v) for k, v in p.items()}
        for cb in self._palette_cbs:
            cb()

    # ── settings ──
    def save(self):
        theme.save_settings(self.settings)

    def apply(self, *targets, delay_ms=250):
        """Save settings.json and regenerate `targets` (all of them when none are given).

        Bursts (dragging a meter) coalesce: the run starts `delay_ms` after the last call, and a
        call while pixel-theme runs queues one more run afterwards.
        """
        self.save()
        self._pending |= set(targets) if targets else {"*"}
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(delay_ms, self._start)

    def _start(self):
        self._timer = 0
        if self._proc is not None or not self._pending:
            return False
        targets, self._pending = self._pending, set()
        argv = [str(THEME_BIN)]
        if "*" not in targets:
            argv += ["--only", ",".join(sorted(targets))]
        self._proc = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE)
        for cb in self._busy_cbs:
            cb(True)
        self._proc.communicate_utf8_async(None, None, self._done)
        return False

    def _done(self, proc, res):
        try:
            _, _, err = proc.communicate_utf8_finish(res)
        except GLib.Error as e:
            err = e.message
        ok = proc.get_successful()
        self._proc = None
        if not ok and err:
            print("pixel-theme:", err.strip())
        old = self.palette
        self.palette = self._read_palette()
        if self.palette != old:
            for cb in self._palette_cbs:
                cb()
        for cb in self._busy_cbs:
            cb(False)
        if self._pending:
            self._start()
