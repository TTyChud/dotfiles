"""network: wi-fi radio, nearby networks (connect / disconnect), wired state and the IPv4 address.

Every nmcli call runs in a thread; results come back on the main loop with GLib.idle_add.
"""
import subprocess
import threading

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, spawn

TITLE = "network"
ICON = 0xF05A9
WIDTH = 360

I_LOCK = 0xF033E
I_ETHERNET = 0xF0200

ui.add_css("""
.net-row { background: @surface; border: 1px solid @border; }
.net-row:not(.active):hover { background: @surfaceHi; border-color: @dim; }
.net-row.active { background: @accent; border-color: @accent; }
.net-row.active label { color: @onAccent; }
button.net-pick { all: unset; padding: 2px 8px; min-height: 20px; }
.net-row .lock { color: @textFaint; font-size: 12px; }
.net-row .sub { color: @textFaint; }
.net-row.active button.btn {
  background: @deep; border-color: @deep; color: @onAccent;
  padding: 0 8px; min-height: 16px; margin: 2px;
}
.net-row.active button.btn:hover { background: @bright; border-color: @bright; }
.net-pw { margin: 4px 0 2px 0; }
.net-wired .icon { color: @textFaint; }
.net-foot { border-top: 1px solid @border; padding-top: 8px; margin-top: 4px; }
.net-foot .val { color: @accent; }
""")


# ── nmcli helpers (pure; no GTK) ────────────────────────────────────────────
def split_t(line):
    """Split one `nmcli -t` line: fields are ':'-separated, '\\:' and '\\\\' are escapes."""
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def parse_wifi(text):
    """`IN-USE,SSID,SIGNAL,SECURITY` lines -> networks, one per SSID (strongest AP), hidden SSIDs
    dropped, the connected one first, then by signal."""
    best = {}
    for line in text.splitlines():
        f = split_t(line)
        if len(f) < 4 or not f[1]:
            continue
        try:
            signal = int(f[2])
        except ValueError:
            signal = 0
        sec = f[3].strip()
        net = {"ssid": f[1], "signal": signal, "secure": sec not in ("", "--"), "active": f[0].strip() == "*"}
        old = best.get(net["ssid"])
        if old is None:
            best[net["ssid"]] = net
        else:
            if net["signal"] > old["signal"]:
                old.update(signal=net["signal"], secure=net["secure"])
            old["active"] = old["active"] or net["active"]
    return sorted(best.values(), key=lambda n: (not n["active"], -n["signal"], n["ssid"].lower()))


def parse_devices(text):
    devs = []
    for line in text.splitlines():
        f = split_t(line)
        if len(f) >= 4:
            devs.append({"dev": f[0], "type": f[1], "state": f[2], "conn": f[3]})
    return devs


def saved_wifi(text):
    return {f[0] for f in map(split_t, text.splitlines()) if len(f) >= 2 and f[1] == "802-11-wireless"}


def cells(signal):
    """Signal percent -> 0..4 lit cells."""
    return 0 if signal <= 0 else max(1, min(4, (signal + 24) // 25))


def _run(argv, timeout=90):
    """Run an nmcli action -> (ok, message). The message is nmcli's last stderr line."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except OSError as e:
        return False, str(e)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    lines = [ln.strip() for ln in (r.stderr or r.stdout).splitlines() if ln.strip()]
    msg = lines[-1] if lines else ""
    if msg.startswith("Error: "):
        msg = msg[7:]
    return r.returncode == 0, msg


def probe():
    """Everything the popup shows, read from nmcli (runs in a thread)."""
    devs = parse_devices(run_out(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"]))
    wifi = next((d for d in devs if d["type"] == "wifi"), None)
    eths = [d for d in devs if d["type"] == "ethernet"]
    radio = run_out(["nmcli", "radio", "wifi"]).strip() == "enabled"
    nets = []
    if wifi and radio:
        nets = parse_wifi(run_out(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY",
                                   "dev", "wifi", "list", "--rescan", "no"]))
    saved = saved_wifi(run_out(["nmcli", "-t", "-f", "NAME,TYPE", "con", "show"]))
    active = next((d for d in eths + ([wifi] if wifi else []) if d["state"] == "connected"), None)
    ip = ""
    if active:
        for line in run_out(["nmcli", "-t", "-f", "IP4.ADDRESS", "dev", "show", active["dev"]]).splitlines():
            f = split_t(line)
            if len(f) >= 2 and f[1]:
                ip = f[1]
                break
    return {"wifi": wifi, "eths": eths, "radio": radio, "nets": nets, "saved": saved,
            "active": active, "ip": ip}


def _bg(work, done):
    """work() in a thread, then done(result) on the main loop."""
    def go():
        res = work()
        GLib.idle_add(lambda: done(res) and False)

    threading.Thread(target=go, daemon=True).start()


# ── widgets ─────────────────────────────────────────────────────────────────
class Signal(Gtk.DrawingArea):
    """Four rising pixel bars; `lit` of them in the accent (white on the accent row)."""

    def __init__(self, ctx, lit, on_accent=False):
        super().__init__(content_width=15, content_height=11, valign=Gtk.Align.CENTER)
        self.ctx, self.lit, self.on_accent = ctx, lit, on_accent
        self.set_draw_func(self._draw)

    def _draw(self, area, cr, w, h):
        on, off = ("onAccent", "deep") if self.on_accent else ("accent", "surfaceHi")
        for i in range(4):
            bh = round(h * (i + 1) / 4)
            cr.set_source_rgba(*self.ctx.color(on if i < self.lit else off))
            cr.rectangle(i * 4, h - bh, 3, bh)
            cr.fill()


class Network:
    def __init__(self, ctx, popup):
        self.ctx, self.popup = ctx, popup
        self.alive = True
        self.state = None
        self.busy = None        # ssid being connected, "" for other actions, None when idle
        self.expanded = None    # ssid whose password entry is open
        self._key = None
        self._probing = self._again = False
        popup.connect("close-request", self._closed)

        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.append(ui.section("wi-fi", first=True))
        self.toggle = ui.Toggle("wi-fi on", True, self._radio)
        self.toggle.set_hexpand(True)
        self.rescan = ui.button("rescan", self._rescan, ui.I_RELOAD)
        self.box.append(ui.hbox(self.toggle, self.rescan))

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.list.append(ui.hint("reading networks…"))
        scroll = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=230)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(self.list)
        self.box.append(scroll)

        self.status = ui.label("", wrap=True)
        self.status.set_visible(False)
        self.box.append(self.status)

        self.wired = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        self.box.append(self.wired)

        foot = Gtk.Box(spacing=8)
        foot.add_css_class("net-foot")
        foot.append(ui.label("ip", "key"))
        self.ip = ui.label("", "val", ellipsize=True)
        self.ip.set_hexpand(True)
        foot.append(self.ip)
        foot.append(ui.button("settings", self._settings, ui.I_COG))
        self.box.append(foot)

        self.refresh()
        popup.every(5000, self.refresh)

    def _closed(self, *_):
        self.alive = False
        return False

    # ── reading ──
    def refresh(self):
        if self._probing:
            self._again = True
            return True
        self._probing = True
        _bg(probe, self._got)
        return True

    def _got(self, st):
        self._probing = False
        if not self.alive:
            return
        if self._again:
            self._again = False
            self.refresh()
        self.state = st
        active = st["active"]
        self.popup.set_subtitle(active["conn"] if active else "offline")
        self.ip.set_label(st["ip"].split("/")[0] if st["ip"] else "none")
        if self.busy is None:
            self.toggle.set_active(st["radio"])
        self.toggle.set_sensitive(st["wifi"] is not None)
        self.rescan.set_sensitive(st["wifi"] is not None and st["radio"])
        self._fill_list()
        self._fill_wired()

    # ── wi-fi list ──
    def _fill_list(self, force=False):
        st = self.state
        if st is None:
            return
        key = (tuple((n["ssid"], cells(n["signal"]), n["secure"], n["active"]) for n in st["nets"]),
               st["radio"], st["wifi"] is not None, self.busy, self.expanded)
        if not force and (key == self._key or self.expanded is not None):
            return  # unchanged, or a password is being typed
        self._key = key
        while (c := self.list.get_first_child()) is not None:
            self.list.remove(c)
        if st["wifi"] is None:
            self.list.append(ui.hint("no wi-fi device"))
        elif not st["radio"]:
            self.list.append(ui.hint("wi-fi is off"))
        elif not st["nets"]:
            self.list.append(ui.hint("no networks in range; try rescan"))
        else:
            for net in st["nets"]:
                self.list.append(self._row(net))

    def _row(self, net):
        item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        row = Gtk.Box()
        row.add_css_class("net-row")
        if net["active"]:
            row.add_css_class("active")
        pick = Gtk.Button(hexpand=True)
        pick.add_css_class("net-pick")
        inner = Gtk.Box(spacing=8)
        inner.append(Signal(self.ctx, cells(net["signal"]), net["active"]))
        name = ui.label(net["ssid"], ellipsize=True)
        name.set_hexpand(True)
        inner.append(name)
        if self.busy == net["ssid"]:
            inner.append(ui.label("connecting…", "sub"))
        if net["secure"]:
            inner.append(ui.icon(I_LOCK, "lock"))
        pick.set_child(inner)
        pick.set_tooltip_text(f"{net['signal']}%")
        pick.connect("clicked", lambda _b: self._pick(net))
        row.append(pick)
        if net["active"]:
            row.append(ui.button("disconnect", self._disconnect))
        item.append(row)
        if self.expanded == net["ssid"]:
            pw = ui.entry(placeholder="password")
            pw.set_visibility(False)
            go = ui.button("connect", lambda: self._connect_pw(net["ssid"], pw), primary=True)
            pw.connect("activate", lambda _e: self._connect_pw(net["ssid"], pw))
            box = ui.hbox(pw, go, spacing=6)
            box.add_css_class("net-pw")
            item.append(box)
            GLib.idle_add(lambda: pw.grab_focus() and False)
        return item

    # ── actions ──
    def _pick(self, net):
        if self.busy is not None or net["active"]:
            return
        ssid = net["ssid"]
        if ssid in self.state["saved"]:
            self._act(["nmcli", "con", "up", "id", ssid], ssid, f"connecting to {ssid}…")
        elif not net["secure"]:
            self._act(["nmcli", "dev", "wifi", "connect", ssid], ssid, f"connecting to {ssid}…")
        else:
            self.expanded = None if self.expanded == ssid else ssid
            self._fill_list(force=True)

    def _connect_pw(self, ssid, entry):
        pw = entry.get_text()
        if not pw or self.busy is not None:
            return
        self.expanded = None
        self._act(["nmcli", "dev", "wifi", "connect", ssid, "password", pw], ssid, f"connecting to {ssid}…")

    def _disconnect(self):
        wifi = self.state and self.state["wifi"]
        if wifi and self.busy is None:
            self._act(["nmcli", "dev", "disconnect", wifi["dev"]], "", "disconnecting…")

    def _radio(self, on):
        if self.busy is not None:
            self.toggle.set_active(not on)
            return
        self.expanded = None
        self._act(["nmcli", "radio", "wifi", "on" if on else "off"], "",
                  "turning wi-fi on…" if on else "turning wi-fi off…", rescan_after=on)

    def _rescan(self):
        if self.busy is None:
            self._act(["nmcli", "dev", "wifi", "rescan"], "", "scanning…", rescan_after=True)

    def _act(self, argv, busy, text, rescan_after=False):
        self.busy = busy
        self._say(text, "accent")
        self._fill_list(force=True)

        def done(res):
            ok, msg = res
            self.busy = None
            if not self.alive:
                return
            self._say("" if ok else (msg.lower() or "failed"), None if ok else "warn")
            self._fill_list(force=True)
            self.refresh()
            if ok and rescan_after:  # scan results land a few seconds later
                self.popup.every(3000, lambda: self.refresh() and False)

        _bg(lambda: _run(argv), done)

    def _say(self, text, cls=None):
        for c in ("accent", "warn"):
            self.status.remove_css_class(c)
        if cls:
            self.status.add_css_class(cls)
        self.status.set_label(text)
        self.status.set_visible(bool(text))

    def _settings(self):
        self.popup.close()
        spawn("kitty", "-e", "nmtui")

    # ── wired ──
    def _fill_wired(self):
        eths = self.state["eths"]
        self.wired.set_visible(bool(eths))
        while (c := self.wired.get_first_child()) is not None:
            self.wired.remove(c)
        if not eths:
            return
        self.wired.append(ui.section("wired"))
        for d in eths:
            row = Gtk.Box(spacing=8)
            row.add_css_class("net-wired")
            row.append(ui.icon(I_ETHERNET))
            row.append(ui.label(d["dev"], "key"))
            up = d["state"] == "connected"
            val = ui.label(d["conn"] if up and d["conn"] else d["state"], "accent" if up else "faint",
                           xalign=1.0, ellipsize=True)
            val.set_hexpand(True)
            row.append(val)
            self.wired.append(row)


def build(ctx, popup):
    return Network(ctx, popup).box
