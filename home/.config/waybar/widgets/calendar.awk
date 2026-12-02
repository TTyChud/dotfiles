# Desktop month calendar for waybar (custom module, interval exec, return-type json).
# Run as: LC_ALL=C.UTF-8 gawk -f calendar.awk -v on=#hex -v onfg=#hex -v dim=#hex -v faint=#hex -v text=#hex
# Week starts on Monday; today is a filled accent cell, weekends are dimmer.

function c(col, s) { return "<span color='" col "'>" s "</span>" }

BEGIN {
    now = systime()
    y = strftime("%Y", now) + 0; m = strftime("%m", now) + 0; today = strftime("%d", now) + 0
    first = mktime(sprintf("%d %d 1 12 0 0", y, m))
    dow = strftime("%u", first) + 0            # 1 = monday
    days = strftime("%d", mktime(sprintf("%d %d 0 12 0 0", y, m + 1))) + 0
    title = tolower(strftime("%B %Y", now))
    out = c(dim, title) "\\n" c(faint, "mo tu we th fr ") c(faint, "sa su")
    line = ""
    for (i = 1; i < dow; i++) line = line "   "
    col = dow
    for (d = 1; d <= days; d++) {
        cell = sprintf("%2d", d)
        if (d == today) cell = "<span background='" on "' color='" onfg "'>" cell "</span>"
        else cell = c(col >= 6 ? faint : text, cell)
        line = line cell (col < 7 ? " " : "")
        if (col == 7 || d == days) { out = out "\\n" line; line = ""; col = 1 } else col++
    }
    printf "{\"text\":\"%s\",\"class\":\"calendar\"}\n", out
}
