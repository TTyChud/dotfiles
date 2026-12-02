"""keys: niri shortcuts recorded by pressing them (keybind.kdl), keyboard layouts (input.kdl).

Both files are the user's own: a write replaces only the edited token or line, keeps a
one-time .bak, is checked with `niri validate` before and after, and is undone if niri
rejects it. niri reloads its config by itself.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk

from .. import ui
from ..core import run_out

NIRI_DIR = Path.home() / ".config/niri"
CONFIG = Path(os.environ.get("NIRI_CONFIG") or NIRI_DIR / "config.kdl")
KEYBIND = NIRI_DIR / "keybind.kdl"
INPUT = NIRI_DIR / "input.kdl"
XKB_SYMBOLS = Path(os.environ.get("XKB_CONFIG_ROOT") or "/usr/share/X11/xkb") / "symbols"

I_UNDO = 0xF054C  # undo (arrow back)

TABS = [("apps", "apps"), ("windows", "windows"), ("focus", "focus"), ("moving", "moving"),
        ("workspaces", "workspaces"), ("screenshots", "screenshots"), ("system", "media, system"),
        ("layout", "layout")]

SWITCHES = [("", "none"), ("grp:alt_shift_toggle", "Alt+Shift"), ("grp:ctrl_shift_toggle", "Ctrl+Shift"),
            ("grp:win_space_toggle", "Win+Space"), ("grp:caps_toggle", "Caps Lock")]

ui.add_css("""
.keyrow { min-height: 28px; }
button.btn.combo { padding: 3px 8px; }
button.btn.combo.rec { color: @accent; border-color: @accent; background: @bg; }
button.btn.undo { padding: 3px 6px; }
""")


# ── kdl, line by line ───────────────────────────────────────────────────────
_STR = r'"(?:[^"\\]|\\.)*"'
_BIND = re.compile(r'^(\s*)([A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*)((?:\s+[a-z][a-z0-9-]*=(?:' + _STR
                   + r'|[^\s{"]+))*)\s*\{')
_PROP = re.compile(r'([a-z][a-z0-9-]*)=(' + _STR + r'|[^\s{"]+)')
_TOKEN = re.compile(_STR + r'|;|[^\s;"]+')
_XKB_LINE = re.compile(r'^(\s*)(layout|options)(\s+)"((?:[^"\\]|\\.)*)"')


def _code(lines):
    """Each line with its comments (// and /* */) blanked out; strings kept."""
    out, block = [], False
    for line in lines:
        res, i, quoted, esc = [], 0, False, False
        while i < len(line):
            c = line[i]
            if block:
                if line.startswith("*/", i):
                    block = False
                    i += 1
            elif quoted:
                res.append(c)
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    quoted = False
            elif c == '"':
                quoted = True
                res.append(c)
            elif line.startswith("//", i):
                break
            elif line.startswith("/*", i):
                block = True
                i += 1
            else:
                res.append(c)
            i += 1
        out.append("".join(res).rstrip("\r\n"))
    return out


def _braces(code, stack, opened=None):
    """Push the node name for each `{` and pop for each `}` (strings skipped).
    opened: gets a copy of the stack after every push."""
    quoted = esc = False
    seg = 0
    for i, c in enumerate(code):
        if quoted:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c == "{":
            words = code[seg:i].split()
            stack.append(words[0] if words else "")
            if opened is not None:
                opened.append(list(stack))
            seg = i + 1
        elif c in "};":
            if c == "}" and stack:
                stack.pop()
            seg = i + 1


def _close(code, i):
    """code[i] is `{`: index just past its matching `}` on this line, or -1."""
    depth, quoted, esc = 0, False, False
    for j in range(i, len(code)):
        c = code[j]
        if quoted:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
    return -1


def _unquote(s):
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return re.sub(r'\\(.)', r'\1', s[1:-1])
    return s


_MODS = {"mod": "mod", "super": "mod", "win": "mod", "mod4": "mod", "ctrl": "ctrl", "control": "ctrl",
         "alt": "alt", "mod1": "alt", "shift": "shift", "iso_level3_shift": "mod5", "mod5": "mod5",
         "hyper": "hyper", "mod3": "hyper"}


def norm(combo):
    """Comparable form: niri key names are case-insensitive and Mod is Super."""
    parts = combo.split("+")
    return frozenset(_MODS.get(p.lower(), p.lower()) for p in parts[:-1]), parts[-1].lower()


class Bind:
    __slots__ = ("line", "start", "end", "combo", "title", "action", "name", "raw")


def _statement(action):
    """Tokens of the first action, e.g. ['spawn', '"kitty"']."""
    toks = []
    for t in _TOKEN.findall(action):
        if t == ";":
            break
        toks.append(t)
    return toks


def readable(action):
    """`spawn "kitty"` → `spawn kitty`; `focus-column-left` → `focus column left`."""
    toks = _statement(action)
    if not toks:
        return "nothing"
    name, args = toks[0], [_unquote(t) for t in toks[1:]]
    if name == "spawn" and args:
        return " ".join(["spawn", os.path.basename(args[0]), *args[1:]])
    if name == "spawn-sh" and args:
        parts = [p.strip() for p in re.split(r";|&&|\|\|", args[0])]
        return "sh: " + next((p for p in parts if p and not re.match(r"\w+=", p)), args[0])
    return " ".join([name.replace("-", " "), *args])


def category(combo, name, body):
    key = combo.split("+")[-1].lower()
    if "workspace" in name:
        return "workspaces"
    if key.startswith("xf86"):
        return "system"
    if "screenshot" in name or key == "print" or re.search(r"\b(grim|screenshot)", body):
        return "screenshots"
    if name in ("spawn", "spawn-sh"):
        return "apps"
    if name.startswith("focus-"):
        return "focus"
    if name.startswith("move-"):
        return "moving"
    if any(w in name for w in ("window", "column", "maximize", "fullscreen", "floating")):
        return "windows"
    return "system"


def parse(text):
    """-> (single-line binds, every bound key as (norm, title, line) incl. multi-line binds)."""
    raw = text.splitlines()
    binds, keys, stack = [], [], []
    for n, code in enumerate(_code(raw)):
        if stack == ["binds"]:
            m = _BIND.match(code)
            if m and raw[n][m.start(2):m.end(2)] == m.group(2) and not code.lstrip().startswith("/-"):
                combo = m.group(2)
                props = {k: v for k, v in _PROP.findall(m.group(3))}
                title = props.get("hotkey-overlay-title", "null")
                title = _unquote(title) if title.startswith('"') else ""
                end = _close(code, m.end() - 1)
                if end > 0 and not code[end:].strip():
                    b = Bind()
                    b.line, b.start, b.end, b.combo, b.raw = n, m.start(2), m.end(2), combo, raw[n]
                    b.action = code[m.end():end - 1].strip()
                    b.name = (_statement(b.action) or [""])[0]
                    b.title = title or readable(b.action)
                    binds.append(b)
                    keys.append((norm(combo), b.title, n))
                else:
                    keys.append((norm(combo), title or f"the bind on line {n + 1}", n))
        _braces(code, stack)
    return binds, keys


def _find_block(code, path):
    """(open line, close line) of the first block at `path` (e.g. input/keyboard/xkb), or None."""
    stack, start = [], None
    for n, c in enumerate(code):
        opened = []
        _braces(c, stack, opened)
        if start is None and path in opened:
            start = n
        if start is not None and stack[:len(path)] != path:
            return start, n
    return None


def xkb_read(text):
    """Current `layout` and `options` strings of the xkb block (None when unset)."""
    lines = text.splitlines()
    code = _code(lines)
    blk = _find_block(code, ["input", "keyboard", "xkb"])
    found = {}
    if blk:
        for n in range(blk[0] + 1, blk[1]):
            m = _XKB_LINE.match(code[n])
            if m and m.group(2) not in found:
                found[m.group(2)] = _unquote('"' + m.group(4) + '"')
    return found.get("layout"), found.get("options")


def xkb_set(text, key, value):
    """Set (or with an empty value remove) `key "value"` in input { keyboard { xkb { } } }."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    code = _code(lines)
    q = '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"' if value else ""
    blk = _find_block(code, ["input", "keyboard", "xkb"])
    if blk is None:
        if not value:
            return text
        for path, inner in ((["input", "keyboard"], ["xkb"]), (["input"], ["keyboard", "xkb"]), ([], None)):
            outer = _find_block(code, path) if path else None
            if path and outer is None:
                continue
            ind = re.match(r"\s*", lines[outer[0]]).group(0) + "    " if outer else ""
            inner = inner or ["input", "keyboard", "xkb"]
            block = [f"{ind}{'    ' * i}{name} {{{nl}" for i, name in enumerate(inner)]
            block.append(f"{ind}{'    ' * len(inner)}{key} {q}{nl}")
            block += [f"{ind}{'    ' * i}}}{nl}" for i in reversed(range(len(inner)))]
            if outer:
                if outer[0] == outer[1]:
                    raise ValueError(f"{INPUT.name}: put the {path[-1]} block on several lines to edit it here")
                lines[outer[0] + 1:outer[0] + 1] = block
            else:
                if lines and not lines[-1].endswith(("\n", "\r")):
                    lines[-1] += nl
                lines += block
            return "".join(lines)
    o, c = blk
    if o == c:
        raise ValueError(f"{INPUT.name}: put the xkb block on several lines to edit it here")
    for n in range(o + 1, c):
        m = _XKB_LINE.match(code[n])
        if m and m.group(2) == key:
            if not value:
                del lines[n]
            else:
                rm = _XKB_LINE.match(lines[n])
                lines[n] = lines[n][:rm.start(4) - 1] + q + lines[n][rm.end(4) + 1:]
            return "".join(lines)
    if not value:
        return text
    ind = next((re.match(r"\s*", lines[n]).group(0) for n in range(o + 1, c) if code[n].strip()),
               re.match(r"\s*", lines[c]).group(0) + "    ")
    lines.insert(c, f"{ind}{key} {q}{nl}")
    return "".join(lines)


# ── safe writes ─────────────────────────────────────────────────────────────
_backed_up = set()


def _read(path):
    try:
        return path.read_bytes().decode()
    except FileNotFoundError:
        return ""


def _write(path, text):
    path = path.resolve()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode())
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _backup(path):
    """One copy of the user's file before pixel-settings first edits it (never overwritten).
    An existing .bak is the user's own, so ours then goes next to it."""
    if path in _backed_up or not path.exists():
        return
    for bak in (path.with_name(path.name + ".bak"), path.with_name(path.name + ".pixel-settings.bak")):
        if not bak.exists():
            shutil.copy2(path, bak)
            break
    _backed_up.add(path)


def _niri_error(out):
    for pat in (r"╰─▶\s*(.+)", r"╰──+\s+(\S.*)", r"×\s*(.+)"):
        hits = [m.group(1).strip() for m in map(lambda ln: re.search(pat, ln), out.splitlines()) if m]
        if hits:
            return hits[-1]
    return out.strip().splitlines()[-1] if out.strip() else "niri validate failed"


def _validate(config):
    try:
        r = subprocess.run(["niri", "validate", "-c", str(config)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"niri validate: {e}"
    return None if r.returncode == 0 else _niri_error(r.stderr + r.stdout)


def _prevalidate(path, text):
    """Check the edit on a scratch copy of the config dir, so niri never sees a bad file."""
    root = CONFIG.parent
    try:
        rel = path.relative_to(root)
    except ValueError:
        return None
    with tempfile.TemporaryDirectory(prefix="pixel-keys-") as tmp:
        shutil.copytree(root, tmp, dirs_exist_ok=True, symlinks=False,
                        ignore=shutil.ignore_patterns("*.bak", ".*"))
        (Path(tmp) / rel).write_bytes(text.encode())
        return _validate(Path(tmp) / CONFIG.name)


def commit(path, new, old):
    """Back up once, write atomically, `niri validate`; restore `old` if niri rejects it.
    Returns None or an error line."""
    err = _prevalidate(path, new)
    if err:
        return err
    try:
        _backup(path)
        _write(path, new)
    except OSError as e:
        return str(e)
    err = _validate(CONFIG)
    if err:
        try:
            _write(path, old)
        except OSError as e:
            return f"{err}; restoring {path.name} failed: {e}"
    return err


def in_thread(job, done):
    """Run job() off the main loop; done(result) back on it."""
    def work():
        res = job()
        GLib.idle_add(lambda: done(res) and False)

    threading.Thread(target=work, daemon=True).start()


def rebind_text(text, line, raw, new):
    """New keybind.kdl text with the combo on `raw` (expected at `line`) replaced by `new`.
    -> ("ok", text, line, start, end) | ("taken", message) | ("error", message)"""
    binds, keys = parse(text)
    b = next((b for b in binds if b.line == line and b.raw == raw), None) \
        or next((b for b in binds if b.raw == raw), None)
    if b is None:
        return ("error", f"{KEYBIND.name} changed on disk; reopen settings")
    nk = norm(new)
    taken = next((title for k, title, n in keys if k == nk and n != b.line), None)
    if taken:
        return ("taken", f"{new} is taken by {taken}")
    lines = text.splitlines(keepends=True)
    lines[b.line] = lines[b.line][:b.start] + new + lines[b.line][b.end:]
    return ("ok", "".join(lines), b.line, b.start, b.start + len(new))


# ── key recording ───────────────────────────────────────────────────────────
_MODKEYS = {getattr(Gdk, f"KEY_{n}") for n in (
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L",
    "Meta_R", "Hyper_L", "Hyper_R", "ISO_Level3_Shift", "ISO_Level5_Shift", "Caps_Lock", "Num_Lock")}
_NAMES = {"space": "Space", "slash": "Slash", "backslash": "Backslash", "bracketleft": "BracketLeft",
          "bracketright": "BracketRight", "comma": "Comma", "period": "Period", "minus": "Minus",
          "equal": "Equal", "semicolon": "Semicolon", "apostrophe": "Apostrophe", "grave": "Grave"}
_MASKS = [(Gdk.ModifierType.SUPER_MASK, "Mod"), (Gdk.ModifierType.CONTROL_MASK, "Ctrl"),
          (Gdk.ModifierType.ALT_MASK, "Alt"), (Gdk.ModifierType.SHIFT_MASK, "Shift")]


def key_name(display, keyval, keycode):
    """niri name of the key, from its unshifted keysym on the first layout."""
    ok, kv, *_ = display.translate_key(keycode, 0, 0)
    kv = kv if ok and kv else Gdk.keyval_to_lower(keyval)
    name = Gdk.keyval_name(kv)
    if not name:
        return None
    if 0x10080000 <= kv <= 0x1008FFFF and not name.startswith("XF86"):
        name = "XF86" + name  # GDK drops the prefix xkb (and niri) expect
    if name in _NAMES:
        return _NAMES[name]
    return name.upper() if len(name) == 1 else name[0].upper() + name[1:]


def lone_ok(name):
    """Keys fine to bind without a modifier (they never type text)."""
    return name.startswith("XF86") or re.fullmatch(r"F\d+|Print|Pause|Scroll_Lock", name) is not None


# ── page ────────────────────────────────────────────────────────────────────
class Row:
    def __init__(self, page, bind):
        self.bind, self.orig = bind, bind.combo
        self.box = Gtk.Box(spacing=8)
        self.box.add_css_class("keyrow")
        title = ui.label(bind.title, "dim", ellipsize=True)
        title.set_hexpand(True)
        title.set_tooltip_text(bind.action)
        self.btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.btn.add_css_class("btn")
        self.btn.add_css_class("combo")
        self.btn.set_size_request(210, -1)
        self.lbl = ui.label(bind.combo, xalign=0.5, ellipsize=True)
        self.btn.set_child(self.lbl)
        self.btn.connect("clicked", lambda _b: page.record(self))
        self.undo = Gtk.Button(valign=Gtk.Align.CENTER, visible=False)
        self.undo.add_css_class("btn")
        self.undo.add_css_class("undo")
        self.undo.set_child(ui.icon(I_UNDO))
        self.undo.set_tooltip_text(f"back to {self.orig}")
        self.undo.connect("clicked", lambda _b: page.rebind(self, self.orig))
        slot = Gtk.Box()
        slot.set_size_request(30, -1)
        slot.append(self.undo)
        for w in (title, self.btn, slot):
            self.box.append(w)

    def show(self, text=None, recording=False):
        self.lbl.set_label(text or self.bind.combo)
        (self.btn.add_css_class if recording else self.btn.remove_css_class)("rec")
        self.undo.set_visible(norm(self.bind.combo) != norm(self.orig) and not recording)


class KeysPage:
    def __init__(self, ctx):
        self.ctx = ctx
        self.win = ctx.window
        self.rec = None
        self.busy = False
        self.pg = ui.page()
        self.text = _read(KEYBIND)
        binds, _ = parse(self.text)
        seen = {}
        for b in binds:
            i = seen[b.title] = seen.get(b.title, 0) + 1
            if i > 1:
                b.title += " (second)" if i == 2 else f" ({i})"
        groups = {}
        for b in binds:
            groups.setdefault(category(b.combo, b.name, b.action), []).append(b)
        tabs = [(v, t) for v, t in TABS if v in groups or v == "layout"]

        self.stack = Gtk.Stack(vhomogeneous=False, hhomogeneous=False)
        self.tabs = ui.Tabs(tabs, tabs[0][0], self.tab, per_line=5)
        self.pg.append(self.tabs)
        self.head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.head.append(ui.hint("click a shortcut to record a new one; esc cancels"))
        self.status = ui.label("", wrap=True)
        self.status.set_visible(False)
        self.head.append(self.status)
        self.pg.append(self.head)
        if not binds:
            self.say(f"no single-line binds found in {KEYBIND}", "warn")
        for v, _t in tabs:
            if v == "layout":
                self.stack.add_named(self.layout_pane(binds), v)
                continue
            lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            for b in groups[v]:
                lst.append(Row(self, b).box)
            self.stack.add_named(lst, v)
        self.pg.append(self.stack)
        self.tab(tabs[0][0])

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.win.add_controller(keys)
        self.pg.connect("unmap", lambda _w: self.cancel())

    def tab(self, v):
        self.cancel()
        self.stack.set_visible_child_name(v)
        self.head.set_visible(v != "layout")

    def say(self, text, cls="ok"):
        for c in ("ok", "warn", "faint"):
            self.status.remove_css_class(c)
        self.status.add_css_class(cls)
        self.status.set_label(text)
        self.status.set_visible(bool(text))

    # ── recording ──
    def record(self, row):
        if self.busy:
            return
        again = self.rec is row
        self.cancel()
        if again:
            return
        self.rec = row
        row.show("press keys…", recording=True)
        self.say("")
        self.win.capturing_keys = True
        surface = self.win.get_surface()
        if isinstance(surface, Gdk.Toplevel):
            surface.inhibit_system_shortcuts(None)  # so niri hands us its own combos

    def cancel(self):
        if self.rec is None:
            return
        row, self.rec = self.rec, None
        row.show()
        self.win.capturing_keys = False
        surface = self.win.get_surface()
        if isinstance(surface, Gdk.Toplevel):
            surface.restore_system_shortcuts()

    def key(self, _ctrl, keyval, keycode, state):
        if self.rec is None:
            return False
        mods = [n for m, n in _MASKS if state & m]
        if keyval == Gdk.KEY_Escape and not mods:
            self.cancel()
            return True
        if keyval in _MODKEYS:
            return True
        name = key_name(self.win.get_display(), keyval, keycode)
        if not name:
            return True
        if not mods and not lone_ok(name):
            self.say("add a modifier: Mod, Ctrl, Alt or Shift", "faint")
            return True
        row = self.rec
        self.cancel()
        self.rebind(row, "+".join(mods + [name]))
        return True

    # ── writing ──
    def rebind(self, row, combo):
        if self.busy or norm(combo) == norm(row.bind.combo):
            row.show()
            return
        self.cancel()
        self.busy = True
        row.show("saving…")
        b = row.bind

        def job():
            old = _read(KEYBIND)
            res = rebind_text(old, b.line, b.raw, combo)
            if res[0] != "ok":
                return res
            err = commit(KEYBIND, res[1], old)
            return ("error", err) if err else res

        def done(res):
            self.busy = False
            if res[0] == "ok":
                text, line, start, end = res[1:]
                b.combo, b.line, b.start, b.end = combo, line, start, end
                b.raw = text.splitlines()[line]
                self.say(f"{combo}: {b.title}. niri reloaded", "ok")
            else:
                self.say(res[1], "warn")
            row.show()

        in_thread(job, done)

    # ── layout ──
    def layout_pane(self, binds):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        layout, options = xkb_read(_read(INPUT))
        opts = [o for o in (options or "").split(",") if o]
        grp = next((o for o in opts if o.startswith("grp:")), "")
        choices = SWITCHES + ([(grp, grp)] if grp not in dict(SWITCHES) else [])
        state = {"layout": layout or "", "grp": grp, "opts": opts}

        box.append(ui.hint("layouts: xkb codes separated by commas, the first is the default"))
        field = ui.entry(layout or "", "empty: from the system")
        status = ui.label("", wrap=True)
        status.set_visible(False)
        notes = ui.label("", "warn", wrap=True)

        def say(text, cls):
            for c in ("ok", "warn"):
                status.remove_css_class(c)
            status.add_css_class(cls)
            status.set_label(text)
            status.set_visible(bool(text))

        def note():
            msgs = []
            g = state["grp"]
            if g and len([x for x in state["layout"].split(",") if x]) == 1:
                msgs.append("switching needs two layouts or more")
            if g == "grp:caps_toggle" and any(o.startswith("caps:") for o in state["opts"]):
                msgs.append("caps lock is also remapped by " + next(o for o in state["opts"] if o.startswith("caps:")))
            if g == "grp:win_space_toggle":
                hit = next((b for b in binds if norm(b.combo) == norm("Mod+Space")), None)
                if hit:
                    msgs.append(f"Mod+Space is also the niri shortcut for {hit.title}")
            notes.set_label("; ".join(msgs))
            notes.set_visible(bool(msgs))

        def write(key, value, ok_text, done_extra):
            def job():
                old = _read(INPUT)
                try:
                    new = xkb_set(old, key, value)
                except ValueError as e:
                    return str(e)
                return None if new == old else commit(INPUT, new, old)

            def done(err):
                apply_btn.set_sensitive(True)
                switch.set_sensitive(True)
                done_extra(err)
                say(err or ok_text, "warn" if err else "ok")
                note()

            apply_btn.set_sensitive(False)
            switch.set_sensitive(False)
            in_thread(job, done)

        def apply_layout():
            codes = [c.strip() for c in field.get_text().split(",") if c.strip()]
            bad = [c for c in codes if not re.fullmatch(r"[a-z][a-z0-9_-]*", c)
                   or (XKB_SYMBOLS.is_dir() and not (XKB_SYMBOLS / c).is_file())]
            if bad:
                say("unknown layout: " + ", ".join(bad), "warn")
                return
            value = ",".join(codes)
            field.set_text(value)

            def done(err):
                if not err:
                    state["layout"] = value

            write("layout", value, f"layouts: {value or 'from the system'}. niri reloaded", done)

        def pick(g):
            prev = state["grp"]
            opts = [o for o in state["opts"] if not o.startswith("grp:")] + ([g] if g else [])

            def done(err):
                if err:
                    switch.set_value(prev)
                else:
                    state["grp"], state["opts"] = g, opts

            write("options", ",".join(opts), f"options: {','.join(opts) or 'none'}. niri reloaded", done)

        apply_btn = ui.button("apply", apply_layout, ui.I_CHECK, primary=True)
        field.connect("activate", lambda _e: apply_layout())
        box.append(ui.hbox(field, apply_btn))
        switch = ui.Chooser("switch layouts with", choices, grp, pick)
        box.append(switch)
        box.append(status)
        box.append(notes)
        box.append(ui.hint("us, gb, de, fr, es, it, pl, ru, ua… Empty: niri takes the layouts set with "
                           "localectl. This edits the xkb block in ~/.config/niri/input.kdl."))
        note()

        def system_layout():
            m = re.search(r"X11 Layout:\s*(\S+)", run_out(["localectl", "status"]))
            return m.group(1) if m else None

        in_thread(system_layout, lambda v: v and field.set_placeholder_text(f"empty: from the system ({v})"))
        return box


def build(ctx):
    return KeysPage(ctx).pg
