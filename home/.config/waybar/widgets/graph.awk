# Desktop graph widget for waybar (custom module, persistent exec, return-type json).
# Run as: LC_ALL=C.UTF-8 gawk -f graph.awk -v src=cpu|ram|temp|net -v style=blocks|dots
#         -v cols=32 -v rows=4 -v on=#hex -v off=#hex -v dim=#hex [-v tfile=/sys/.../temp1_input]
# Draws a scrolling history out of block elements (▁..█) or braille dots (2×4 per cell),
# one sample per second. Written for pixel-theme; colours come from the generated config.

function clamp(x, a, b) { return x < a ? a : (x > b ? b : x) }

function human(bps,    u, i) {
    split("B K M G", u, " ")
    i = 1
    while (bps >= 1000 && i < 4) { bps /= 1024; i++ }
    return (bps < 10 && i > 1 ? sprintf("%.1f", bps) : sprintf("%d", bps)) u[i]
}

function readfile(path,    line, out) {
    out = ""
    while ((getline line < path) > 0) out = out line "\n"
    close(path)
    return out
}

# ── samples: set V (0..1) and TXT (header value) ──
function sample_cpu(    s, f, total, idle, dt, di) {
    s = readfile("/proc/stat")
    split(substr(s, 1, index(s, "\n") - 1), f, " ")
    total = f[2] + f[3] + f[4] + f[5] + f[6] + f[7] + f[8] + f[9]
    idle = f[5] + f[6]
    dt = total - ptotal; di = idle - pidle
    ptotal = total; pidle = idle
    V = dt > 0 ? clamp((dt - di) / dt, 0, 1) : 0
    TXT = sprintf("%d%%", V * 100 + 0.5)
}

function sample_ram(    line, f, tot, avail) {
    while ((getline line < "/proc/meminfo") > 0) {
        split(line, f, " ")
        if (f[1] == "MemTotal:") tot = f[2]
        else if (f[1] == "MemAvailable:") avail = f[2]
    }
    close("/proc/meminfo")
    V = tot > 0 ? clamp((tot - avail) / tot, 0, 1) : 0
    TXT = sprintf("%.1f / %.1f G", (tot - avail) / 1048576, tot / 1048576)
}

function sample_temp(    t) {
    t = 0
    if (tfile != "") { getline t < tfile; close(tfile) }
    t = t / 1000
    V = clamp((t - 30) / 70, 0, 1)
    TXT = sprintf("%d°C", t + 0.5)
}

function sample_net(    line, f, rx, tx, drx, dtx, i, mx) {
    rx = 0; tx = 0
    while ((getline line < "/proc/net/dev") > 0) {
        if (index(line, ":") == 0) continue
        sub(/:/, " ", line)
        split(line, f, " ")
        if (f[1] == "lo") continue
        rx += f[2]; tx += f[10]
    }
    close("/proc/net/dev")
    drx = prx == "" ? 0 : rx - prx
    dtx = ptx == "" ? 0 : tx - ptx
    prx = rx; ptx = tx
    RATE = drx + dtx
    # auto-scale to the busiest second in view, at least 64 KiB/s
    mx = 65536
    for (i = 0; i < N; i++) if (raw[i] > mx) mx = raw[i]
    if (RATE > mx) mx = RATE
    NETMAX = mx
    V = clamp(RATE / mx, 0, 1)
    TXT = "↓" human(drx) " ↑" human(dtx)
}

# ── rendering ──
function cell_block(level) {   # 0..8 eighths
    return level <= 0 ? " " : substr(BLOCKS, level, 1)
}

function render(    r, c, out, line, lvl, hd, k, b, l, rr, run, runon, ch, onp, pad, head) {
    out = ""
    for (r = ROWS - 1; r >= 0; r--) {
        line = ""; run = ""; runon = -1
        for (c = 0; c < COLS; c++) {
            if (STYLE == "dots") {
                b = 0
                for (k = 0; k < 2; k++) {
                    hd = int(hist[2 * c + k] * ROWS * 4 + 0.5)
                    l = clamp(hd - r * 4, 0, 4)
                    if (r == 0 && l == 0) l = -1  # baseline dot
                    b += k == 0 ? (l == -1 ? 0x40 : LBITS[l]) : (l == -1 ? 0x80 : RBITS[l])
                }
                ch = sprintf("%c", 10240 + b)
                onp = !(r == 0 && b == 192 && hist[2 * c] * ROWS * 4 < 0.5 && hist[2 * c + 1] * ROWS * 4 < 0.5)
            } else {
                hd = int(hist[c] * ROWS * 8 + 0.5)
                lvl = clamp(hd - r * 8, 0, 8)
                if (r == 0 && lvl == 0) { ch = "▁"; onp = 0 } else { ch = cell_block(lvl); onp = 1 }
            }
            # group runs of the same colour into one span
            if (onp != runon && run != "") { line = line span(runon, run); run = "" }
            runon = onp; run = run ch
        }
        if (run != "") line = line span(runon, run)
        out = out (out == "" ? "" : "\\n") line
    }
    head = LABEL
    pad = COLS - length(head) - length(TXT)
    if (pad < 1) pad = 1
    return "<span color='" DIM "'>" head "</span>" sprintf("%" pad "s", "") "<span color='" ON "'>" TXT "</span>\\n" out
}

function span(onp, s) {
    return "<span color='" (onp ? ON : OFF) "'>" s "</span>"
}

BEGIN {
    SRC = src; STYLE = (style == "dots" ? "dots" : "blocks")
    COLS = cols > 0 ? cols : 32; ROWS = rows > 0 ? rows : 4
    ON = on; OFF = off; DIM = dim
    LABEL = (src == "ram" ? "memory" : (src == "temp" ? "temperature" : (src == "net" ? "network" : "cpu")))
    BLOCKS = "▁▂▃▄▅▆▇█"
    # braille: filling k dots from the bottom of the left / right column
    LBITS[0] = 0; LBITS[1] = 64; LBITS[2] = 68; LBITS[3] = 70; LBITS[4] = 71
    RBITS[0] = 0; RBITS[1] = 128; RBITS[2] = 160; RBITS[3] = 176; RBITS[4] = 184
    N = STYLE == "dots" ? COLS * 2 : COLS
    for (i = 0; i < N; i++) { hist[i] = 0; raw[i] = 0 }
    prx = ""; ptx = ""
    while (1) {
        if (SRC == "ram") sample_ram()
        else if (SRC == "temp") sample_temp()
        else if (SRC == "net") sample_net()
        else sample_cpu()
        for (i = 0; i < N - 1; i++) { hist[i] = hist[i + 1]; raw[i] = raw[i + 1] }
        hist[N - 1] = V; raw[N - 1] = (SRC == "net" ? RATE : 0)
        if (SRC == "net") for (i = 0; i < N; i++) hist[i] = clamp(raw[i] / NETMAX, 0, 1)
        printf "{\"text\":\"%s\",\"class\":\"%s\"}\n", render(), SRC
        fflush()
        system("sleep 1")
    }
}
