"""clock: the time, a month calendar, and the notification centre's state (swaync)."""
import calendar
import threading
import time

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, spawn

TITLE = "clock"
ICON = 0xF0150
WIDTH = 560

I_LEFT = 0xF004D        # arrow-left
I_RIGHT = 0xF0054       # arrow-right
I_BELL = 0xF009A
I_BELL_QUIET = 0xF009C  # bell-outline
I_BELL_RING = 0xF009E
I_OPEN = 0xF03D7        # open-in-app

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAYS = ["mo", "tu", "we", "th", "fr", "sa", "su"]
ROWS = 6  # always six weeks, so the card keeps its height while paging months
REFRESH_MS = 2000

ui.add_css("""
.clk-left { min-width: 250px; }
.clk-rule { min-width: 1px; background: @border; }
.clk-time { font-family: "Tiny5"; font-size: 32px; color: @text; }
.clk-time.clk-colon { color: @accent; }
.clk-date { color: @textFaint; margin-bottom: 8px; }
button.clk-nav { all: unset; color: @textDim; padding: 0 6px; }
button.clk-nav:hover { color: @accent; }
button.clk-month { all: unset; color: @text; padding: 0 6px; }
button.clk-month:hover { color: @accent; }
.clk-wd { color: @textFaint; }
.clk-day { min-width: 30px; min-height: 22px; color: @text; }
.clk-day.clk-weekend { color: @textDim; }
.clk-day.clk-today { background: @accent; color: @onAccent; }
.clk-ntf-head { padding-bottom: 6px; border-bottom: 1px solid @border; }
.clk-ntf-head .icon { color: @textDim; }
button.clk-chip { all: unset; background: @surface; border: 1px solid @border; color: @textDim; padding: 0 8px; }
button.clk-chip:hover { background: @surfaceHi; color: @text; }
button.clk-chip.on { background: @accent; border-color: @accent; color: @onAccent; }
button.clk-chip:disabled { opacity: 0.4; }
button.clk-flat { all: unset; color: @textFaint; padding: 0 4px; }
button.clk-flat:hover { color: @text; }
button.clk-flat:disabled { opacity: 0.4; }
.clk-bell { font-size: 22px; color: @textFaint; }
.clk-bell.accent { color: @accent; }
""")


def month_grid(year, month):
    """ROWS weeks of 7 day numbers (Monday first), 0 for days outside the month."""
    weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(year, month)
    return weeks + [[0] * 7] * (ROWS - len(weeks))


def shift_month(year, month, delta):
    i = year * 12 + (month - 1) + delta
    return i // 12, i % 12 + 1


def in_thread(work, done):
    """work() in a thread, then done(result) on the GTK main loop."""
    threading.Thread(target=lambda: GLib.idle_add(done, work()), daemon=True).start()


def flat(text, css, on_click, icon_cp=None):
    b = Gtk.Button()
    b.add_css_class(css)
    b.set_child(ui.icon(icon_cp) if icon_cp else ui.label(text, xalign=0.5))
    b.connect("clicked", lambda _b: on_click())
    return b


def build(ctx, popup):
    root = Gtk.Box(spacing=14)
    root.append(_left(popup))
    rule = Gtk.Box()
    rule.add_css_class("clk-rule")
    root.append(rule)
    root.append(_right(popup))
    return root


# ── left: time, date, calendar ──────────────────────────────────────────────
def _left(popup):
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    col.add_css_class("clk-left")

    hh = ui.label("", "clk-time")
    mm = ui.label("", "clk-time")
    col.append(ui.hbox(hh, ui.label(":", "clk-time", "clk-colon"), mm, spacing=0))
    date = ui.label("", "clk-date")
    col.append(date)

    shown = {}  # year, month on screen; today
    title = Gtk.Button()
    title.add_css_class("clk-month")
    title.set_tooltip_text("back to today")
    title_lbl = ui.label("", xalign=0.5)
    title.set_child(title_lbl)
    title.set_hexpand(True)
    nav = ui.hbox(flat("", "clk-nav", lambda: page(-1), I_LEFT), title,
                  flat("", "clk-nav", lambda: page(1), I_RIGHT), spacing=0)
    col.append(nav)

    grid = Gtk.Grid(column_spacing=4, row_spacing=4, column_homogeneous=True)
    for c, wd in enumerate(WEEKDAYS):
        grid.attach(ui.label(wd, "clk-wd", xalign=0.5), c, 0, 1, 1)
    cells = []
    for r in range(ROWS):
        for c in range(7):
            cell = ui.label("", "clk-day", xalign=0.5)
            if c >= 5:
                cell.add_css_class("clk-weekend")
            grid.attach(cell, c, r + 1, 1, 1)
            cells.append(cell)
    col.append(grid)

    def render():
        y, m = shown["ym"]
        title_lbl.set_label(f"{MONTHS[m - 1]} {y}")
        today = shown["today"]
        for i, d in enumerate(n for week in month_grid(y, m) for n in week):
            cell = cells[i]
            cell.set_label(str(d) if d else "")
            if d and (y, m, d) == today:
                cell.add_css_class("clk-today")
            else:
                cell.remove_css_class("clk-today")

    def page(delta):
        shown["ym"] = shift_month(*shown["ym"], delta)
        render()

    def to_today():
        shown["ym"] = shown["today"][:2]
        render()

    title.connect("clicked", lambda _b: to_today())

    def tick():
        now = time.localtime()
        hh.set_label(f"{now.tm_hour:02d}")
        mm.set_label(f"{now.tm_min:02d}")
        today = (now.tm_year, now.tm_mon, now.tm_mday)
        if shown.get("today") != today:  # first tick, or midnight passed
            date.set_label(f"{DAYS[now.tm_wday]}, {now.tm_mday} {MONTHS[now.tm_mon - 1]}")
            popup.set_subtitle(time.strftime("week %V", now))
            shown.setdefault("ym", today[:2])
            shown["today"] = today
            render()
        return True

    tick()
    popup.every(1000, tick)
    return col


# ── right: notifications (swaync) ───────────────────────────────────────────
def _right(popup):
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)

    state = {"dnd": None, "busy": False}

    dnd = flat("do not disturb", "clk-chip", lambda: toggle_dnd())
    dnd.set_sensitive(False)  # until swaync answers
    clear = flat("clear", "clk-flat", lambda: clear_all())
    clear.set_sensitive(False)
    head_lbl = ui.label("notifications")
    head_lbl.set_hexpand(True)
    head = ui.hbox(ui.icon(I_BELL), head_lbl, dnd, clear, spacing=6)
    head.add_css_class("clk-ntf-head")
    col.append(head)

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                   valign=Gtk.Align.START, halign=Gtk.Align.CENTER, margin_top=24)
    bell = ui.icon(I_BELL_QUIET, "clk-bell")
    bell.set_halign(Gtk.Align.CENTER)
    status = ui.label("…", "faint", xalign=0.5)
    open_btn = ui.button("open", lambda: open_center(), I_OPEN)
    open_btn.set_halign(Gtk.Align.CENTER)
    open_btn.set_margin_top(6)
    open_btn.set_visible(False)
    for w in (bell, status, open_btn):
        body.append(w)
    col.append(body)

    def show(res):
        state["busy"] = False
        dnd_out, count_out = res
        d = dnd_out.strip().lower()
        state["dnd"] = d == "true" if d in ("true", "false") else None
        dnd.set_sensitive(state["dnd"] is not None)
        (dnd.add_css_class if state["dnd"] else dnd.remove_css_class)("on")
        try:
            n = int(count_out.strip())
        except ValueError:
            n = None
        clear.set_sensitive(bool(n))
        open_btn.set_visible(bool(n))
        status.remove_css_class("faint")
        bell.remove_css_class("accent")
        if n is None:
            bell.set_label(chr(I_BELL_QUIET))
            status.set_label("swaync is not running")
            status.add_css_class("faint")
        elif n == 0:
            bell.set_label(chr(I_BELL_QUIET))
            status.set_label("all quiet, nothing new")
            status.add_css_class("faint")
        else:
            bell.set_label(chr(I_BELL_RING))
            bell.add_css_class("accent")
            status.set_label(f"{n} in history")
        return False

    def read(*pre):
        """Run the swaync commands `pre` (if any), then read DND and the count, off the main loop."""
        if state["busy"] and not pre:
            return True
        state["busy"] = True

        def work():
            for argv in pre:
                run_out(argv, timeout=2)
            return (run_out(["swaync-client", "-sw", "-D"], timeout=2),
                    run_out(["swaync-client", "-sw", "-c"], timeout=2))

        in_thread(work, show)
        return True

    def toggle_dnd():
        if state["dnd"] is not None:
            read(["swaync-client", "-sw", "-df" if state["dnd"] else "-dn"])

    def clear_all():
        read(["swaync-client", "-sw", "-C"])

    def open_center():
        popup.close()
        spawn("swaync-client", "-t", "-sw")

    read()
    popup.every(REFRESH_MS, read)
    return col
