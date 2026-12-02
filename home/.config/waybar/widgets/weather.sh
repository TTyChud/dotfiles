#!/bin/sh
# Desktop weather widget for waybar (custom module, continuous exec, return-type json).
# usage: weather.sh LAT LON UNITS(celsius|fahrenheit) CITY COLS ON DIM FAINT TEXT
# Data: open-meteo.com (no key): weather, and air quality (US AQI, PM2.5) from its air-quality API.
# Prints a placeholder when no place is set or offline; the air line is left out when only that request fails.
# Runs forever: refreshes every 15 min by wall clock (so a suspend counts), retries every 30 s while offline.
lat=$1 lon=$2 units=$3 city=$4 cols=$5 on=$6 dim=$7 faint=$8 text=$9

if [ -z "$lat" ] || [ -z "$lon" ]; then
    printf '{"text":"<span color='"'%s'"'>weather</span>\\n<span color='"'%s'"'>set a place in settings → widgets</span>","class":"unset"}\n' "$dim" "$faint"
    exec sleep infinity
fi

if [ "$units" = fahrenheit ]; then wu=mph; else wu=kmh; fi
render() { printf '%s' "$json" | aq="$aq" LC_ALL=C.UTF-8 gawk -v city="$city" -v cols="$cols" -v on="$on" -v dim="$dim" -v faint="$faint" -v text="$text" -v wu="$( [ "$wu" = mph ] && echo mph || echo km/h)" '
function c(col, s) { return "<span color=\x27" col "\x27>" s "</span>" }
function icon(code, day) {
    if (code == 0) return day ? "\xee\x8c\x8d" : "\xee\x8c\xab"          # sunny / clear night
    if (code <= 3) return day ? "\xee\x8c\x82" : "\xee\x8d\xbe"          # cloudy
    if (code == 45 || code == 48) return "\xee\x8c\x93"                   # fog
    if (code >= 51 && code <= 57) return "\xee\x8c\x99"                   # drizzle
    if (code >= 61 && code <= 67) return "\xee\x8c\x98"                   # rain
    if (code >= 71 && code <= 77) return "\xee\x8c\x9a"                   # snow
    if (code >= 80 && code <= 82) return "\xee\x8c\x99"                   # showers
    if (code >= 85 && code <= 86) return "\xee\x8c\x9a"                   # snow showers
    return "\xee\x8c\x9d"                                                 # thunder
}
function words(code) {
    if (code == 0) return "clear"
    if (code <= 2) return "partly cloudy"
    if (code == 3) return "overcast"
    if (code == 45 || code == 48) return "fog"
    if (code >= 51 && code <= 57) return "drizzle"
    if (code >= 61 && code <= 67) return "rain"
    if (code >= 71 && code <= 77) return "snow"
    if (code >= 80 && code <= 82) return "showers"
    if (code >= 85 && code <= 86) return "snow showers"
    return "thunderstorm"
}
function aqi_words(a) {
    if (a <= 50) return "good"
    if (a <= 100) return "moderate"
    if (a <= 150) return "sensitive"
    if (a <= 200) return "unhealthy"
    if (a <= 300) return "very unhealthy"
    return "hazardous"
}
function num(obj, key,    m) {
    if (match(obj, "\"" key "\":-?[0-9.]+", m)) { sub(".*:", "", m[0]); return m[0] + 0 }
    return ""
}
function arr(obj, key, out,    m, s) {
    if (match(obj, "\"" key "\":\\[[^]]*\\]", m)) {
        s = m[0]; sub(/^[^[]*\[/, "", s); sub(/\]$/, "", s); gsub(/"/, "", s)
        return split(s, out, ",")
    }
    return 0
}
function rnd(x) { return int(x + (x < 0 ? -0.5 : 0.5)) }
function spaces(n) { return n > 0 ? sprintf("%" n "s", "") : "" }
# one line on a three-column grid: l at the left edge, m from column `mid`, r flush right.
# lw/mw/rw are visible widths (markup excluded); a right part that does not fit is dropped.
function row(l, lw, m, mw, r, rw,    s, used, g) {
    s = l; used = lw
    if (mw) { g = mid - used; if (g < 1) g = 1; s = s spaces(g) m; used += g + mw }
    if (rw && cols - used - rw >= 1) s = s spaces(cols - used - rw) r
    return s
}
{ all = all $0 }
END {
    if (all == "" || !match(all, /"current":\{[^}]*\}/, cm)) {
        printf "{\"text\":\"%s\\n%s\",\"class\":\"offline\"}\n", c(dim, "weather"), c(faint, "offline")
        exit
    }
    cur = cm[0]
    t = num(cur, "temperature_2m"); code = num(cur, "weather_code"); day = num(cur, "is_day")
    hum = num(cur, "relative_humidity_2m"); wind = num(cur, "wind_speed_10m")
    mid = int(cols / 3) + 1
    # header: label left, place right
    place = tolower(city)
    if (length(place) > cols - 9) place = substr(place, 1, cols - 10) "…"
    out = row(c(dim, "weather"), 7, "", 0, c(faint, place), length(place))
    # now: icon, temperature, condition | air quality index
    tt = sprintf("%d°", rnd(t)); cond = words(code)
    l = c(on, icon(code, day)) "  " c(text, tt) "  " c(dim, cond); lw = 1 + 2 + length(tt) + 2 + length(cond)
    r = rw = ""
    if (match(ENVIRON["aq"], /"current":\{[^}]*\}/, am) && (aqi = num(am[0], "us_aqi")) != "") {
        av = sprintf("%d", rnd(aqi)); r = c(faint, "aqi ") c(aqi > 100 ? on : text, av); rw = 4 + length(av)
    }
    out = out "\\n" row(l, lw, "", 0, r, rw)
    # details: wind | humidity | what the index means
    wv = sprintf("%d %s", rnd(wind), wu); hv = sprintf("%d%%", rnd(hum))
    cat = rw ? aqi_words(aqi) : ""
    out = out "\\n" row(c(faint, "\xee\x8d\x8b") " " c(text, wv), 2 + length(wv),
                        c(faint, "\xee\x8d\xb3") " " c(text, hv), 2 + length(hv), c(dim, cat), length(cat))
    # the next three days, on the same grid
    n = arr(all, "time", days); arr(all, "weather_code", codes)
    arr(all, "temperature_2m_max", hi); arr(all, "temperature_2m_min", lo)
    k = 0
    for (i = 2; i <= n && i <= 4; i++) {
        split(days[i], ymd, "-")
        wd = tolower(substr(strftime("%a", mktime(ymd[1] " " ymd[2] " " ymd[3] " 12 0 0")), 1, 2))
        h = sprintf("%d°", rnd(hi[i])); lt = sprintf("/%d°", rnd(lo[i]))
        fc[++k] = c(dim, wd) " " c(on, icon(codes[i] + 0, 1)) " " c(text, h) c(faint, lt)
        fw[k] = length(wd) + 3 + length(h) + length(lt)
    }
    if (k) out = out "\\n" row(fc[1], fw[1], fc[2], fw[2], fc[3], fw[3])
    printf "{\"text\":\"%s\",\"class\":\"weather\"}\n", out
}'
}

last=0
while :; do
    now=$(date +%s)
    if [ $((now - last)) -ge 900 ]; then
        json=$(curl -fsS --max-time 8 "https://api.open-meteo.com/v1/forecast?latitude=$lat&longitude=$lon&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,is_day&daily=weather_code,temperature_2m_max,temperature_2m_min&forecast_days=4&timezone=auto&temperature_unit=$units&wind_speed_unit=$wu" 2>/dev/null)
        aq=$(curl -fsS --max-time 8 "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=$lat&longitude=$lon&current=us_aqi,pm2_5" 2>/dev/null)
        render
        case $json in *'"current":{'*) last=$now ;; esac
    fi
    sleep 30
done
