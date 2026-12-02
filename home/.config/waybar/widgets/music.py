"""Desktop music widget for waybar: every MPRIS player, followed live over D-Bus.

Runs with the pixel-settings venv (it has PyGObject):
  python music.py --cols 32 --on HEX --off HEX --dim HEX --faint HEX --text HEX
      the player (persistent exec of a custom module, return-type json): one line per change
  python music.py tabs --cols 32 --off HEX --tab HEX --on HEX --dim HEX --faint HEX --text HEX
      the source tabs sitting on top of the player's frame (another custom module)
  python music.py toggle | next | previous      control the player the widget shows
  python music.py cycle 1 | cycle -1            show the next / previous player (tab click)

The widget shows one player at a time: the one you picked last (cycle) or the one that
started playing last, whichever happened later. The player process writes what it shows to
$XDG_RUNTIME_DIR/pixel-music/current; the tabs and the click handlers read it from there.

Position: MPRIS players need not signal the position. It is interpolated from the last
known value, corrected by the Seeked signal and by reading Position once a second. Some
players (souvlaki-based ones like melt) only refresh Position when play/pause changes, so a
value that repeats while playing is ignored; for melt, `melt status` supplies the position.
"""
import argparse
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import gi

os.environ.setdefault("GIO_USE_VFS", "local")  # the state-file monitor needs no gvfs daemon
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

PREFIX = "org.mpris.MediaPlayer2."
PATH = "/org/mpris/MediaPlayer2"
IFACE = "org.mpris.MediaPlayer2.Player"
IGNORED = {PREFIX + "playerctld"}  # a proxy for the other players, not a player
STATE = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/pixel-{os.getuid()}") / "pixel-music"
SELECTED = STATE / "selected"  # "<bus name>\t<unix time>": the last cycle
CURRENT = STATE / "current"    # "<bus name shown>\n" then "<bus name>\t<status>\n" per player, in tab order
CALL_MS = 1000
MELT_TIME = re.compile(r"\[(\d+(?::\d\d){1,2})/(\d+(?::\d\d){1,2})\]")


# ── shared helpers ──────────────────────────────────────────────────────────
def bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def list_players(conn):
    names = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                           None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, CALL_MS, None).unpack()[0]
    return sorted(n for n in names if n.startswith(PREFIX) and n not in IGNORED)


def read_selected():
    try:
        name, t = SELECTED.read_text().split("\t")
        return name, float(t)
    except (OSError, ValueError):
        return "", 0.0


def write_atomic(path, text):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)


def short(name):
    """org.mpris.MediaPlayer2.firefox.instance_1_42 -> firefox"""
    return name[len(PREFIX):].split(".")[0] or name


# ── click handlers ──────────────────────────────────────────────────────────
def read_current():
    """-> (bus name shown, [(bus name, status)] in tab order)"""
    try:
        lines = CURRENT.read_text().splitlines()
    except OSError:
        return "", []
    return (lines[0] if lines else ""), [tuple(line.split("\t", 1)) for line in lines[1:] if "\t" in line]


def control(action, step):
    conn = bus()
    current, listed = read_current()
    players = [name for name, _ in listed] or list_players(conn)
    if not players:
        return
    if current not in players:
        current = players[0]
    if action == "cycle":
        target = players[(players.index(current) + step) % len(players)]
        write_atomic(SELECTED, f"{target}\t{time.time()}")
        return
    method = {"toggle": "PlayPause", "next": "Next", "previous": "Previous"}[action]
    try:
        conn.call_sync(current, PATH, IFACE, method, None, None, Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error as e:
        print(f"music: {short(current)}: {e.message}", file=sys.stderr)


# ── drawing ─────────────────────────────────────────────────────────────────
_last = None


def emit(text, cls):
    global _last
    line = json.dumps({"text": text, "class": cls}, ensure_ascii=False)
    if line == _last:
        return
    _last = line
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except BrokenPipeError:  # waybar went away
        os._exit(0)


def span(color, text, background=None):
    bg = f" background='{background}'" if background else ""
    return f"<span color='{color}'{bg}>{GLib.markup_escape_text(text)}</span>"


def cells(s):
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def fit(s, n):
    """Cut `s` to n terminal cells (wide CJK glyphs take two)."""
    if cells(s) <= n:
        return s
    out, w = "", 0
    for ch in s:
        cw = cells(ch)
        if w + cw > n - 1:
            break
        out, w = out + ch, w + cw
    return out + "…"


def clock(us):
    s = max(0, int(us // 1_000_000))
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"


def parse_clock(text):
    s = 0
    for part in text.split(":"):
        s = s * 60 + int(part)
    return s * 1_000_000


class Player:
    def __init__(self, name):
        self.name = name
        self.status = "Stopped"
        self.title = self.artist = self.track = ""
        self.length = 0
        self.rate = 1.0
        self.base = 0          # µs at self.base_t
        self.base_t = time.monotonic()
        self.raw = None        # the last Position the player reported
        self.played_at = 0.0   # unix time it last started playing
        self.loaded = False    # shown once its first GetAll answered

    def position(self):
        pos = self.base
        if self.status == "Playing":
            pos += (time.monotonic() - self.base_t) * 1_000_000 * self.rate
        return min(pos, self.length) if self.length > 0 else pos

    def rebase(self, pos):
        self.base, self.base_t = pos, time.monotonic()


class Widget:
    def __init__(self, opts):
        self.o = opts
        self.conn = bus()
        self.players = {}   # bus name -> Player
        self.owners = {}    # unique name -> {bus name}
        self.selected = read_selected()
        self.current = None
        self.written = None
        self.ticks = 0
        self.melt_busy = False
        self.conn.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                   "/org/freedesktop/DBus", PREFIX.rstrip("."),
                                   Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, self.on_owner)
        self.conn.signal_subscribe(None, "org.freedesktop.DBus.Properties", "PropertiesChanged", PATH, IFACE,
                                   Gio.DBusSignalFlags.NONE, self.on_props)
        self.conn.signal_subscribe(None, IFACE, "Seeked", PATH, None, Gio.DBusSignalFlags.NONE, self.on_seeked)
        STATE.mkdir(parents=True, exist_ok=True)
        self.monitor = Gio.File.new_for_path(str(STATE)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.monitor.connect("changed", self.on_state_file)
        for name in list_players(self.conn):
            self.conn.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                           GLib.Variant("(s)", (name,)), GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, CALL_MS,
                           None, self.on_owner_reply, name)
        GLib.timeout_add(1000, self.tick)
        self.update()

    # players come and go
    def add(self, name, owner):
        self.drop(name)
        self.players[name] = Player(name)
        self.owners.setdefault(owner, set()).add(name)
        self.fetch(name)

    def drop(self, name):
        self.players.pop(name, None)
        for owner in [o for o, names in self.owners.items() if name in names]:
            self.owners[owner].discard(name)
            if not self.owners[owner]:
                del self.owners[owner]

    def on_owner_reply(self, conn, res, name):
        try:
            owner = conn.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        self.add(name, owner)
        self.update()

    def on_owner(self, conn, sender, path, iface, signal, params, *_):
        name, old, new = params.unpack()
        if not name.startswith(PREFIX) or name in IGNORED:
            return
        if old:
            self.drop(name)
        if new:
            self.add(name, new)
        self.update()

    # what the players say
    def fetch(self, name):
        self.conn.call(name, PATH, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (IFACE,)),
                       GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, CALL_MS, None, self.on_getall, name)

    def on_getall(self, conn, res, name):
        try:
            props = conn.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        if name in self.players:
            self.apply(self.players[name], props)
            self.players[name].loaded = True
            self.update()

    def on_props(self, conn, sender, path, iface, signal, params, *_):
        _, changed, invalidated = params.unpack()
        for name in self.owners.get(sender, ()):
            if name in self.players:
                self.apply(self.players[name], changed)
                if invalidated:
                    self.fetch(name)
        self.update()

    def on_seeked(self, conn, sender, path, iface, signal, params, *_):
        for name in self.owners.get(sender, ()):
            if name in self.players:
                self.players[name].rebase(params.unpack()[0])
        self.update()

    def apply(self, p, props):
        if "Metadata" in props:
            meta = props["Metadata"] or {}
            artist = meta.get("xesam:artist") or ""
            title = str(meta.get("xesam:title") or "")
            track = str(meta.get("mpris:trackid") or "")
            try:
                length = int(meta.get("mpris:length") or 0)
            except (TypeError, ValueError):
                length = 0
            if (title, track, length) != (p.title, p.track, p.length):
                if "Position" not in props:  # a new song starts at 0 until the player says otherwise
                    p.rebase(0)
                    p.raw = None
                    self.fetch(p.name)
            p.title, p.track, p.length = title, track, length
            p.artist = ", ".join(map(str, artist)) if isinstance(artist, (list, tuple)) else str(artist)
        if "Rate" in props:
            p.rebase(p.position())
            p.rate = float(props["Rate"] or 1.0) or 1.0
        if "PlaybackStatus" in props and props["PlaybackStatus"] != p.status:
            p.rebase(p.position())
            if props["PlaybackStatus"] == "Playing":
                p.played_at = time.time()
            p.status = props["PlaybackStatus"]
            if "Position" not in props:
                self.fetch(p.name)
        if "Position" in props:
            pos = int(props["Position"])
            # only a new value moves the clock: some players repeat a stale Position while playing
            # (they refresh it on play/pause only), and the interpolation is better than that
            if pos != p.raw:
                p.rebase(pos)
            p.raw = pos

    def melt(self, p):
        """melt keeps its MPRIS Position stale after a seek; its CLI knows the real one."""
        if self.melt_busy:
            return
        try:
            proc = Gio.Subprocess.new(["melt", "status"], Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        self.melt_busy = True

        def done(proc, res):
            self.melt_busy = False
            try:
                _, out, _ = proc.communicate_utf8_finish(res)
            except GLib.Error:
                return
            m = MELT_TIME.findall(out or "")
            if not m or self.players.get(p.name) is not p:
                return
            pos = parse_clock(m[-1][0])
            if abs(pos - p.position()) > 1_500_000:  # it counts whole seconds: only take real jumps
                p.rebase(pos)
                self.update()

        proc.communicate_utf8_async(None, None, done)

    # which player to show
    def on_state_file(self, monitor, file, other, event):
        sel = read_selected()
        if sel != self.selected:
            self.selected = sel
            self.update()

    def pick(self):
        loaded = [p for p in self.players.values() if p.loaded]
        if not loaded:
            return None
        order = sorted(self.players)
        sel_name, sel_t = self.selected

        def rank(p):
            chosen = max(p.played_at, sel_t if p.name == sel_name else 0.0)
            return chosen, p.status == "Playing", p.status == "Paused", -order.index(p.name)

        return max(loaded, key=rank)

    def tick(self):
        self.ticks += 1
        p = self.players.get(self.current)
        if p is not None:
            self.fetch(p.name)  # fresh Position, and metadata a player forgot to signal
            if short(p.name) == "melt" and p.status != "Stopped":
                self.melt(p)
        if self.ticks % 5 == 0:
            for name in self.players:
                if name != self.current:
                    self.fetch(name)
        self.update()
        return True

    # drawing
    def update(self):
        p = self.pick()
        name = p.name if p else None
        if name != self.current:
            self.current = name
            if p is not None:
                self.fetch(name)
        shown = f"{name or ''}\n" + "".join(f"{n}\t{self.players[n].status}\n"
                                             for n in sorted(self.players) if self.players[n].loaded)
        if shown != self.written:
            self.written = shown
            write_atomic(CURRENT, shown)
        emit(*self.render(p))

    def render(self, p):
        o, cols = self.o, self.o.cols
        if p is None:
            return span(o.dim, "♪ music") + "\n" + span(o.faint, fit("silence — nothing playing", cols)), "idle"
        head = {"Playing": "▶ playing", "Paused": "‖ paused"}.get(p.status, "■ stopped")
        pos = p.position()
        if p.length > 0:
            times = f"{clock(pos)} / {clock(p.length)}"
        else:  # no length and Position always 0 (firefox): there is no timeline to show
            times = clock(pos) if p.raw else ""
        pad = " " * max(1, cols - cells(head) - cells(times))
        filled = min(cols, round(pos / p.length * cols)) if p.length > 0 else 0
        return "\n".join([
            span(o.dim, head + pad + times),
            span(o.text, fit(p.title or ("stopped" if p.status == "Stopped" else "unknown"), cols)),
            span(o.faint, fit(p.artist, cols) or " "),
            span(o.on, "▬" * filled) + span(o.off, "▬" * (cols - filled)),
        ]), p.status.lower()


# ── the source tabs ─────────────────────────────────────────────────────────
def render_tabs(o):
    """Folder tabs on the frame's top edge: the shown player's tab is filled with the frame colour,
    so it reads as part of the frame. Click cycles them; empty (hidden) without players."""
    current, players = read_current()
    if not players:
        return "", "none"

    def label(name, status):
        return f" {({'Playing': '▶', 'Paused': '‖'}).get(status, '■')} {short(name)} "

    def tab(name, status):
        if name == current:
            return span(o.text, label(name, status), o.off)
        return span(o.dim if status == "Playing" else o.faint, label(name, status), o.tab)

    hint = span(o.dim, " ⇄") if len(players) > 1 else ""
    width = sum(cells(label(*p)) + 1 for p in players) + 2
    if width <= o.cols:
        return " ".join(tab(*p) for p in players) + hint, "tabs"
    # too many to fit: the shown one and a count of the rest
    shown = next((p for p in players if p[0] == current), players[0])
    return tab(*shown) + span(o.faint, f" +{len(players) - 1}") + hint, "tabs"


def tabs(opts):
    def changed(*_):
        emit(*render_tabs(opts))

    STATE.mkdir(parents=True, exist_ok=True)
    monitor = Gio.File.new_for_path(str(STATE)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
    monitor.connect("changed", changed)
    changed()
    GLib.MainLoop().run()


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("toggle", "next", "previous", "cycle"):
        step = int(sys.argv[2]) if sys.argv[1] == "cycle" and len(sys.argv) > 2 else 1
        control(sys.argv[1], step)
        return
    is_tabs = len(sys.argv) > 1 and sys.argv[1] == "tabs"
    ap = argparse.ArgumentParser()
    ap.add_argument("--cols", type=int, default=32)
    for key, default in (("on", "#d9577c"), ("off", "#532532"), ("tab", "#26181b"), ("dim", "#957d81"),
                         ("faint", "#685256"), ("text", "#eadedf")):
        ap.add_argument(f"--{key}", default=default)
    opts = ap.parse_args(sys.argv[2:] if is_tabs else sys.argv[1:])
    opts.cols = max(8, opts.cols)
    if is_tabs:
        tabs(opts)
        return
    Widget(opts)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
