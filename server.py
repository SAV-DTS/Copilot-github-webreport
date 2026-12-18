"""TokenMeter-stijl rapport voor GitHub Copilot: verbruik & limieten.

Start: python server.py  ->  http://127.0.0.1:8777
Token: ~/.config/opencode/secrets/github_copilot_token.txt (chmod 600), nooit in argv of logs.
"""
import base64
import datetime
import hmac
import html
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
TAILSCALE_IP = "100.106.42.89"
PORT = 8777
TOKEN_FILE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "secrets", "github_copilot_token.txt")
PASSWORD_FILE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "secrets", "copilot_rapport_password.txt")
HISTORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "history.json")
API = "https://api.github.com"
REFRESH_SECONDS = 300
SAMPLE_SECONDS = 900
_history_lock = threading.Lock()


def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def record_sample(ts, used_n, ent, used_pct):
    with _history_lock:
        hist = load_history()
        if hist and ts - hist[-1]["ts"] < SAMPLE_SECONDS and hist[-1]["used"] == used_n:
            return
        hist.append({"ts": round(ts), "used": used_n, "ent": ent, "pct": round(used_pct, 2)})
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(hist, f)


def sampler():
    while True:
        try:
            collect()
        except Exception:
            pass
        time.sleep(SAMPLE_SECONDS)


def read_token():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def read_password():
    try:
        with open(PASSWORD_FILE, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def gh_get(path, token):
    req = urllib.request.Request(
        API + path,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "copilot-rapport",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return {"ok": True, "data": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": "HTTP %d" % e.code, "detail": e.read().decode("utf-8", "replace")[:300]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def collect():
    token = read_token()
    if not token:
        return {"tokenFound": False, "message": "Token-bestand ontbreekt: " + TOKEN_FILE}

    now = datetime.datetime.now(datetime.timezone.utc)
    result = {"tokenFound": True, "generated": now.isoformat(timespec="seconds"), "nowTs": now.timestamp()}

    user = gh_get("/user", token)
    result["user"] = user
    login = user["data"]["login"] if user.get("ok") else None

    result["copilot"] = gh_get("/copilot_internal/user", token)
    snap = (result["copilot"].get("data", {}).get("quota_snapshots") or {}).get("premium_interactions") or {}
    if result["copilot"].get("ok") and not snap.get("unlimited") and snap.get("entitlement"):
        used_n = snap["entitlement"] - snap.get("remaining", 0)
        record_sample(now.timestamp(), used_n, snap["entitlement"], 100 - snap.get("percent_remaining", 100))

    if login:
        result["premiumUsage"] = gh_get(
            "/users/%s/settings/billing/premium_request/usage?year=%d&month=%d" % (login, now.year, now.month),
            token,
        )
    else:
        result["premiumUsage"] = {"ok": False, "error": "geen login"}
    return result


def parse_reset(s):
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def period_elapsed(reset_dt, now_ts):
    """Verstreken deel van de maandperiode (start = 1e van de maand vóór reset)."""
    if reset_dt is None:
        return None
    start = reset_dt.replace(day=1) - datetime.timedelta(days=1)
    start = start.replace(day=1)
    total = (reset_dt - start).total_seconds()
    done = now_ts - start.timestamp()
    return max(0.0, min(100.0, done / total * 100)) if total > 0 else None


def fmt_pct(v):
    return ("%.1f" % v).replace(".", ",") + "%"


def period_bounds(reset_dt):
    start = (reset_dt.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)
    return start.timestamp(), reset_dt.timestamp()


def forecast_chart(samples, start, reset, now, used_pct, goal):
    W, H, L, R, T, B = 960, 250, 44, 10, 14, 26
    span = reset - start
    y_max = max(100, math.ceil(max(used_pct, goal) * 1.15 / 50) * 50)

    def px(t):
        return L + (W - L - R) * (t - start) / span

    def py(v):
        return (H - B) - (H - B - T) * min(v, y_max) / y_max

    pts = [(px(s["ts"]), py(s["pct"])) for s in samples if start <= s["ts"] <= now]
    nx, ny = px(now), py(used_pct)
    if not pts or abs(pts[-1][0] - nx) > 1:
        pts.append((nx, ny))
    line = " ".join(("M" if i == 0 else "L") + "%.1f,%.1f" % p for i, p in enumerate(pts))
    area = line + " L%.1f,%d L%.1f,%d Z" % (pts[-1][0], H - B, pts[0][0], H - B)
    ex, ey = px(reset), py(goal)
    grid = ""
    for v in range(0, y_max + 1, 50):
        grid += ('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="var(--line)" stroke-width=".7"/>'
                 '<text x="0" y="%.1f" fill="var(--dim)" font-size="11">%d%%</text>') % (
            L, W - R, py(v), py(v), py(v) + 4, v)
    limit = ""
    if y_max >= 100:
        limit = ('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="var(--warm)" stroke-opacity=".45" '
                 'stroke-dasharray="5 5" stroke-width="1"/>') % (L, W - R, py(100), py(100))
    axis = ""
    for i in range(4):
        t = start + span * i / 3
        d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%d %b").lstrip("0")
        axis += '<text x="%.1f" y="%d" fill="var(--dim)" font-size="11" text-anchor="%s">%s</text>' % (
            px(t) if i else L, H - 6, "start" if i == 0 else ("end" if i == 3 else "middle"), d)
    return (
        '<svg viewBox="0 0 %d %d" class="chart" role="img">'
        '<defs><linearGradient id="fg" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="var(--ok)" stop-opacity=".22"/>'
        '<stop offset="1" stop-color="var(--ok)" stop-opacity="0"/></linearGradient></defs>'
        '%s%s<path d="%s" fill="url(#fg)"/>'
        '<path d="%s" fill="none" stroke="var(--ok)" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M%.1f,%.1f L%.1f,%.1f" fill="none" stroke="var(--warm)" stroke-width="2" stroke-dasharray="6 5"/>'
        '<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="var(--dim)" stroke-opacity=".5" stroke-dasharray="3 4"/>'
        '<circle cx="%.1f" cy="%.1f" r="3.5" fill="var(--ok)"/>'
        '<circle cx="%.1f" cy="%.1f" r="3.5" fill="var(--warm)"/>'
        '<text x="%.1f" y="%.1f" text-anchor="end" fill="var(--warm)" font-size="12" font-weight="600">%d%%</text>'
        '%s</svg>'
    ) % (W, H, grid, limit, area, line, nx, ny, ex, ey, nx, nx, T, H - B, nx, ny, ex, ey,
         ex - 4, ey - 10, round(goal), axis)


def daily_chart(samples, start, reset, now):
    day0 = datetime.datetime.fromtimestamp(start, datetime.timezone.utc)
    days = []
    d = day0
    while d.timestamp() < min(reset, now + 86400):
        days.append(d)
        d += datetime.timedelta(days=1)

    def used_at(t):
        val = 0
        for s in samples:
            if s["ts"] <= t:
                val = s["used"]
            else:
                break
        return val

    values = []
    for d in days:
        a = d.timestamp()
        b = min(a + 86400, now)
        values.append((d, max(0, used_at(b) - used_at(a)) if b > a else 0))

    W, H, L, R, T, B = 960, 200, 44, 10, 18, 26
    n = len(values)
    peak = max([v for _, v in values] + [1])
    slot = (W - L - R) / max(n, 1)
    bars = ""
    for i, (d, v) in enumerate(values):
        x = L + slot * i + slot * 0.15
        w = slot * 0.7
        h = (H - B - T) * v / peak
        y = H - B - h
        if v:
            bars += ('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="2" fill="var(--ok)" opacity=".85">'
                     '<title>%s: %d</title></rect>') % (x, y, w, h, d.strftime("%d %b"), v)
            bars += '<text x="%.1f" y="%.1f" text-anchor="middle" fill="var(--txt)" font-size="11">%d</text>' % (
                x + w / 2, y - 4, v)
        bars += '<text x="%.1f" y="%d" text-anchor="middle" fill="var(--dim)" font-size="10">%d</text>' % (
            x + w / 2, H - 8, d.day)
    if not values:
        bars = '<text x="%d" y="%d" fill="var(--dim)" font-size="12">nog geen dagen in deze periode</text>' % (L, H // 2)
    return '<svg viewBox="0 0 %d %d" class="chart" role="img">%s</svg>' % (W, H, bars)


def fmt_pct(v):
    return ("%.1f" % v).replace(".", ",") + "%"


def ring_svg(used, elapsed, color, big, small):
    S, cx, cy, r, sw = 186, 93, 93, 68, 13
    circ = 2 * 3.141592653589793 * r
    used = max(0.0, min(100.0, used))
    dash = circ * used / 100
    inner_r = r - 15
    inner_circ = 2 * 3.141592653589793 * inner_r
    time_arc = ""
    tick = ""
    if elapsed is not None:
        tdash = inner_circ * elapsed / 100
        time_arc = (
            '<circle cx="%d" cy="%d" r="%d" fill="none" style="stroke:var(--track)" stroke-width="4"/>'
            '<circle cx="%d" cy="%d" r="%d" fill="none" stroke="var(--time)" stroke-opacity=".7" stroke-width="4" '
            'stroke-linecap="round" stroke-dasharray="%.1f %.1f" transform="rotate(-90 %d %d)"/>'
        ) % (cx, cy, inner_r, cx, cy, inner_r, tdash, inner_circ, cx, cy)
        angle = elapsed / 100 * 360 - 90
        tick = (
            '<g transform="rotate(%.1f %d %d)"><line x1="%d" y1="%d" x2="%d" y2="%d" '
            'stroke="var(--time)" stroke-width="2" stroke-linecap="round" stroke-opacity=".9"/></g>'
        ) % (angle, cx, cy, cx, cy - r - sw / 2 - 3, cx, cy - r - sw / 2 - 10)
    return (
        '<svg width="%d" height="%d" viewBox="0 0 %d %d" role="img">'
        '<circle cx="%d" cy="%d" r="%d" fill="none" style="stroke:var(--track)" stroke-width="%d"/>'
        '<circle cx="%d" cy="%d" r="%d" fill="none" stroke="%s" stroke-width="%d" stroke-linecap="round" '
        'stroke-dasharray="%.1f %.1f" transform="rotate(-90 %d %d)"/>'
        '%s%s'
        '<text x="%d" y="%d" text-anchor="middle" fill="%s" font-size="31" font-weight="660">%s</text>'
        '<text x="%d" y="%d" text-anchor="middle" fill="#8d97a6" font-size="11.5">%s</text>'
        '</svg>'
    ) % (S, S, S, S, cx, cy, r, sw, cx, cy, r, color, sw, dash, circ, cx, cy,
         time_arc, tick, cx, cy + 4, color, big, cx, cy + 24, small)


def status_svg(glyph, color, sub):
    S, cx, cy, r, sw = 186, 93, 93, 68, 13
    return (
        '<svg width="%d" height="%d" viewBox="0 0 %d %d" role="img">'
        '<circle cx="%d" cy="%d" r="%d" fill="none" style="stroke:var(--track)" stroke-width="%d"/>'
        '<circle cx="%d" cy="%d" r="%d" fill="none" stroke="%s" stroke-width="%d" stroke-dasharray="%.1f %.1f" '
        'transform="rotate(-90 %d %d)"/>'
        '<text x="%d" y="%d" text-anchor="middle" fill="%s" font-size="34" font-weight="600">%s</text>'
        '<text x="%d" y="%d" text-anchor="middle" fill="#8d97a6" font-size="11.5">%s</text>'
        '</svg>'
    ) % (S, S, S, S, cx, cy, r, sw, cx, cy, r, color, sw, 2 * 3.141592653589793 * r, 2 * 3.141592653589793 * r,
         cx, cy, cx, cy + 10, color, glyph, cx, cy + 28, sub)


def pace_of(used, elapsed):
    if elapsed is None:
        return "ok", "ruim"
    if used > elapsed + 10 or used >= 95:
        return "over", "loopt voor op de klok"
    if used > elapsed:
        return "warm", "iets voor op de klok"
    return "ok", "binnen tempo"


def premium_counter(copilot, elapsed_pct, reset_label, reset_dt=None, now_ts=None):
    snap = (copilot.get("quota_snapshots") or {}).get("premium_interactions")
    if not snap:
        return ""
    if snap.get("unlimited"):
        return counter_html(ring_svg(0, elapsed_pct, "var(--ok)", "∞", "onbeperkt"),
                            "Premium requests", "onbeperkt", "ok", "onbeperkt", "", reset_label)
    ent = snap.get("entitlement", 0) or 0
    rem = snap.get("remaining", 0) or 0
    used_n = ent - rem
    used = (100 - snap.get("percent_remaining", 100))
    pace, pace_label = pace_of(used, elapsed_pct)
    col = {"over": "var(--over)", "warm": "var(--warm)", "ok": "var(--ok)"}[pace]
    ring = ring_svg(used, elapsed_pct, col, "%d%%" % round(used), "verbruikt")
    sub = "%s van %s gebruikt" % (used_n, ent)
    if elapsed_pct is not None:
        sub += "<br>%s van de maand voorbij" % fmt_pct(elapsed_pct)
    lines = ["%d over" % rem, "reset %s" % reset_label]
    if reset_dt is not None and now_ts is not None:
        remaining_s = max(0, reset_dt.timestamp() - now_ts)
        lines.append("reset over %s" % humanize(remaining_s))
    foot = " · ".join(lines)
    return counter_html(ring, "Premium requests", sub, pace, pace_label, foot, reset_label)


def humanize(sec):
    d, rest = divmod(int(sec), 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    if d:
        return "%dd %du" % (d, h)
    if h:
        return "%du %02dm" % (h, m)
    return "%dm" % m


def counter_html(ring, label, sub, pace, pace_label, foot, reset_label):
    chip_cls = {"over": "over", "warm": "warm", "ok": "ok"}.get(pace, "")
    return (
        '<div class="counter">%s<div class="c-label">%s</div>'
        '<div class="c-sub">%s</div><div class="c-chip %s">%s</div>'
        '<div class="c-foot">%s</div></div>'
    ) % (ring, html.escape(label), sub, chip_cls, html.escape(pace_label), foot)


def unlimited_card(label):
    return counter_html(status_svg("∞", "var(--ok)", "onbeperkt"), label, "geen limiet",
                        "ok", "onbeperkt", "", "")


def banner(copilot, user_ok):
    if not copilot.get("ok"):
        return ('<section class="hero bad"><div><div class="hero-kicker">status</div>'
                '<div class="hero-name">Limieten niet beschikbaar</div>'
                '<div class="hero-why">%s</div></div></section>') % html.escape(copilot.get("error", ""))
    snap = (copilot.get("data", {}).get("quota_snapshots") or {}).get("premium_interactions") or {}
    if snap.get("unlimited"):
        cls, name, why = "ok", "Onbeperkt", "Geen premium-limiet op dit account"
    else:
        used = 100 - snap.get("percent_remaining", 100)
        rem = snap.get("remaining", 0)
        if used >= 100:
            cls, name = "bad", "Premium requests op"
        elif used >= 90:
            cls, name = "warn", "Premium requests bijna op"
        else:
            cls, name = "ok", "Ruimte genoeg"
        why = "%s premium requests over" % rem
    plan = html.escape(str(copilot.get("data", {}).get("copilot_plan", "?")))
    return (
        '<section class="hero %s"><div><div class="hero-kicker">Copilot · %s</div>'
        '<div class="hero-name">%s</div><div class="hero-why">%s</div></div>'
        '<div class="hero-chips"><div class="chip2"><b>%s</b>plan</div></div></section>'
    ) % (cls, plan, html.escape(name), html.escape(why), plan)


def charts_card(copilot, reset_dt, now_ts):
    snap = (copilot.get("quota_snapshots") or {}).get("premium_interactions") or {}
    if reset_dt is None or snap.get("unlimited") or not snap.get("entitlement"):
        return ""
    start, reset = period_bounds(reset_dt)
    used_pct = 100 - snap.get("percent_remaining", 100)
    period = [s for s in load_history() if start <= s["ts"] <= now_ts]
    days_in = (now_ts - start) / 86400
    rate = used_pct / days_in if days_in > 0 else 0
    goal = rate * (reset - start) / 86400
    goal = max(used_pct, goal)
    forecast = forecast_chart(period, start, reset, now_ts, used_pct, goal)
    daily = daily_chart(period, start, reset, now_ts)
    per_day = used_pct / days_in if days_in > 0 else 0
    verdict = "over de limiet" if goal > 100 else ("krap" if goal >= 95 else "ruim")
    cls = "over" if goal > 100 else ("warm" if goal >= 95 else "ok")
    head = (
        '<div class="fc-head"><div><div class="fc-big">%s</div>'
        '<div class="fc-cap">verwacht bij reset: <b class="%s">%s</b> · gemiddeld <b>%s</b> per dag</div></div>'
        '<span class="c-chip %s">%s</span></div>'
    ) % (fmt_pct(used_pct), cls, fmt_pct(goal), fmt_pct(per_day), cls, verdict)
    fc = ('<section class="card"><div class="card-head"><h2>Forecast</h2>'
          '<span class="sub">cumulatief verbruik met projectie naar het resetmoment</span></div>%s%s'
          '<div class="legend"><span><i style="background:var(--ok)"></i>gebruik</span>'
          '<span><i style="background:var(--warm);opacity:.8"></i>verwachting (gemiddelde tot nu, doorgetrokken)</span>'
          '<span><i style="background:var(--warm);opacity:.45"></i>limiet 100%%</span></div></section>') % (head, forecast)
    dc = ('<section class="card"><div class="card-head"><h2>Per dag</h2>'
          '<span class="sub">premium requests verbruikt per dag deze periode</span></div>%s'
          '<div class="legend"><span>%s</span></div></section>') % (
        daily, "gemeten sinds de start van de meting (elke 15 min)" if period else "nog geen metingen")
    return fc + dc


def billing_card(pu):
    if pu.get("ok"):
        items = pu["data"].get("usageItems", [])
        if not items:
            body = '<div class="info">Geen premium-verbruik deze maand.</div>'
        else:
            rows = "".join(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>$%.2f</td></tr>" % (
                    html.escape(str(i.get("model", "?"))), i.get("grossQuantity", 0),
                    i.get("netQuantity", 0), i.get("netAmount", 0)) for i in items)
            body = ('<table><tr><th>Model</th><th>Bruto</th><th>Netto</th><th>Kosten</th></tr>%s</table>') % rows
    else:
        body = ('<div class="info">Billing-verbruik niet beschikbaar (HTTP 400). GitHub weigert het '
                'verbruiksrapport voor dit token; de limieten hierboven zijn wel actueel.</div>')
    return ('<section class="card"><div class="card-head"><h2>Premium requests per model</h2>'
            '<span class="pill">billing</span></div>%s</section>') % body


def render(data):
    if not data.get("tokenFound"):
        body = ('<section class="card"><div class="err">%s</div>%s</section>'
                % (html.escape(data["message"]), TOKEN_FORM))
        return page(body, "", "", None, "stop")

    now_ts = data["nowTs"]
    cop = data["copilot"]
    reset_dt = parse_reset(cop.get("data", {}).get("quota_reset_date")) if cop.get("ok") else None
    elapsed = period_elapsed(reset_dt, now_ts)
    reset_label = reset_dt.strftime("%d %b").lstrip("0") if reset_dt else "?"

    login = data["user"]["data"]["login"] if data["user"].get("ok") else "?"
    plan = html.escape(str(cop.get("data", {}).get("copilot_plan", "?"))) if cop.get("ok") else "?"

    if cop.get("ok"):
        premium = premium_counter(cop["data"], elapsed, reset_label, reset_dt, now_ts)
        chat = unlimited_card("Chat")
        comp = unlimited_card("Completions")
        limits = ('<div class="rings">%s%s%s</div>') % (premium, chat, comp)
        limits_card = ('<section class="card"><div class="card-head"><h2>Limieten</h2>'
                       '<span class="sub">plan %s · reset %s</span></div>'
                       '<div class="legend"><span><i style="background:var(--ok)"></i>ring = verbruikt</span>'
                       '<span><i style="background:var(--time);opacity:.75"></i>binnenring + streepje = '
                       'tijd verstreken</span></div>%s</section>') % (plan, reset_label, limits)
    else:
        limits_card = ('<section class="card"><div class="err">Copilot-limieten niet opgehaald: %s %s</div>'
                       '%s</section>') % (html.escape(cop.get("error", "")), html.escape(cop.get("detail", "")),
                                          TOKEN_FORM)

    main = (
        banner(cop, data["user"].get("ok"))
        + limits_card
        + charts_card(cop.get("data", {}) if cop.get("ok") else {}, reset_dt, now_ts)
        + billing_card(data["premiumUsage"])
    )
    headline = "%s · plan %s" % (login, plan)
    snap = ((cop.get("data") or {}).get("quota_snapshots") or {}).get("premium_interactions") or {}
    tab_pct = None if snap.get("unlimited") or not snap.get("entitlement") else 100 - snap.get("percent_remaining", 100)
    icon_color = "green"
    if tab_pct is not None:
        icon_color = {"over": "red", "warm": "warm"}.get(pace_of(tab_pct, elapsed)[0], "green")
    if not cop.get("ok") or not data["user"].get("ok"):
        icon_color = "stop"
    tab_note = " (tempo %d%%)" % round(elapsed) if elapsed is not None else ""
    return page(main, headline, data["generated"], tab_pct, icon_color, tab_note)


def page(body, headline, generated="", tab_pct=None, icon_color="green", tab_note=""):
    title = "%s%%%s · Copilot TokenMeter" % (round(tab_pct), tab_note) if tab_pct is not None else "Copilot TokenMeter"
    icon_pct = round(tab_pct) if tab_pct is not None else 0
    gen = ("bijgewerkt " + html.escape(generated)) if generated else ""
    return """<!doctype html>
<html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg?p=%d&c=%s">
<script>(function(){var t=localStorage.getItem("tm-theme")||"dark";document.documentElement.setAttribute("data-theme",t)})();</script>
<style>
  :root{--bg:#1c060c;--card:#14181d;--card-2:#171c22;--line:#232a33;--txt:#e8ecf1;--muted:#8d97a6;--dim:#5d6875;
    --ok:#4ade80;--warm:#fbbf24;--over:#f87171;--time:#60a5fa;--accent:#a78bfa;
    --panel:#101418;--track:#222a33;--hdr:rgb(52 12 26 / 86%%);
    --hero-a:#151b21;--hero-b:#131a16;--hero-ok:#141d18;--hero-warn:#1c1810;--hero-bad:#1e1214;
    --ok-bd:#1f3a2b;--warm-bd:#3d3320;--over-bd:#412426;--ok-bg:#0f1a14;--warm-bg:#1a1610;--over-bg:#1b1214;
    --err-bg:#201416;--err-bd:#3a1f22;--info-bg:#12161a;--hero-bd:#2a323c}
  html[data-theme="light"]{--bg:#f7f1f3;--card:#ffffff;--card-2:#f3eaee;--line:#e3d6db;--txt:#2a1620;--muted:#6b5560;
    --dim:#8f7c84;--ok:#15803d;--warm:#b45309;--over:#b91c1c;--time:#2563eb;--accent:#7c3aed;
    --panel:#f3eaee;--track:#e6dade;--hdr:rgb(255 255 255 / 86%%);
    --hero-a:#fbf6f8;--hero-b:#f6eef1;--hero-ok:#eef8f1;--hero-warn:#fbf5e8;--hero-bad:#fbeeee;--hero-bd:#e3d6db;
    --ok-bd:#b9e2c6;--warm-bd:#f0d9a0;--over-bd:#f2b8b8;--ok-bg:#eaf7ee;--warm-bg:#fdf6e3;--over-bg:#fdecec;
    --err-bg:#fdecec;--err-bd:#f2b8b8;--info-bg:#f3eaee}
  .theme{margin-left:6px;width:34px;height:34px;border-radius:999px;border:1px solid var(--line);background:var(--panel);
    cursor:pointer;font-size:16px;line-height:1;display:flex;align-items:center;justify-content:center;color:var(--txt)}
  .theme .moon{display:none}
  html[data-theme="light"] .theme .sun{display:none}
  html[data-theme="light"] .theme .moon{display:inline}
  *{box-sizing:border-box}
  html,body{margin:0;background:var(--bg);color:var(--txt);
    font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
  header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:14px;padding:14px 22px;
    background:var(--hdr);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
  .brand{display:flex;align-items:center;gap:9px;font-weight:650;letter-spacing:.2px}
  .brand .dot{width:9px;height:9px;border-radius:50%%;background:var(--ok);box-shadow:0 0 12px var(--ok)}
  .headline{color:var(--muted);font-size:13px}
  .spacer{flex:1}
  .meta{color:var(--dim);font-size:12.5px}
  main{max-width:1300px;margin:0 auto;padding:22px}
  .hero{display:flex;gap:18px;align-items:center;flex-wrap:wrap;margin-bottom:18px;padding:16px 20px;
    border-radius:16px;border:1px solid var(--line);background:linear-gradient(135deg,var(--hero-a) 0%%,var(--hero-b) 100%%)}
  .hero.ok{border-color:var(--ok-bd);background:linear-gradient(135deg,var(--hero-ok) 0%%,var(--hero-b) 100%%)}
  .hero.warn{border-color:var(--warm-bd);background:linear-gradient(135deg,var(--hero-warn) 0%%,var(--hero-b) 100%%)}
  .hero.bad{border-color:var(--over-bd);background:linear-gradient(135deg,var(--hero-bad) 0%%,var(--hero-b) 100%%)}
  .hero-kicker{font-size:10.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}
  .hero-name{font-size:23px;font-weight:680;letter-spacing:-.3px;margin-top:2px}
  .hero.ok .hero-name{color:var(--ok)}.hero.warn .hero-name{color:var(--warm)}.hero.bad .hero-name{color:var(--over)}
  .hero-why{color:var(--muted);font-size:12.5px;margin-top:3px}
  .hero-chips{display:flex;gap:8px;margin-left:auto}
  .chip2{display:flex;flex-direction:column;gap:1px;border:1px solid var(--line);border-radius:10px;padding:6px 11px;
    background:var(--panel);font-size:11.5px;color:var(--muted);min-width:120px}
  .chip2 b{color:var(--txt);font-weight:600;font-size:12px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px 16px;margin-bottom:18px}
  .card-head{display:flex;align-items:center;gap:10px;margin-bottom:6px}
  .card-head h2{margin:0;font-size:15px;font-weight:640;letter-spacing:.2px}
  .card-head .sub{color:var(--dim);font-size:12px}
  .pill{font-size:11px;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:2px 8px;background:var(--panel)}
  .legend{display:flex;gap:18px;align-items:center;color:var(--dim);font-size:11.5px;margin:2px 0 14px;flex-wrap:wrap}
  .legend i{display:inline-block;width:22px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
  .rings{display:flex;flex-wrap:wrap;gap:6px 4px;margin-top:8px;justify-content:center}
  .counter{flex:1 1 232px;max-width:290px;padding:6px 4px 2px;text-align:center;display:flex;flex-direction:column;align-items:center}
  .counter > *{width:100%%}
  .counter svg{display:block;margin:0 auto;overflow:visible}
  .c-label{margin-top:2px;font-weight:600;font-size:13.5px}
  .c-sub{color:var(--muted);font-size:12px;margin-top:1px}
  .c-chip{display:inline-block;margin-top:7px;font-size:11.5px;padding:2px 9px;border-radius:999px;border:1px solid var(--line);
    background:var(--panel);color:var(--muted);width:auto!important}
  .c-chip.ok{color:var(--ok);border-color:var(--ok-bd);background:var(--ok-bg)}
  .c-chip.warm{color:var(--warm);border-color:var(--warm-bd);background:var(--warm-bg)}
  .c-chip.over{color:var(--over);border-color:var(--over-bd);background:var(--over-bg)}
  .c-foot{margin-top:6px;color:var(--dim);font-size:11.5px;min-height:20px}
  .err{color:var(--over);font-size:13px;background:var(--err-bg);border:1px solid var(--err-bd);border-radius:10px;padding:9px 12px}
  .info{color:var(--muted);font-size:13px;background:var(--info-bg);border:1px solid var(--line);border-radius:10px;padding:9px 12px}
  table{border-collapse:collapse;width:100%%}
  th,td{border-bottom:1px solid var(--line);padding:.45rem .6rem;text-align:left;font-size:13.5px}
  th{color:var(--dim);font-weight:600;font-size:12px}
  footer{color:var(--dim);font-size:11.5px;text-align:center;padding:8px 0 30px}
  .chart{width:100%%;height:auto;display:block;margin:6px 0 2px;overflow:visible}
  .fc-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin-bottom:4px}
  .fc-big{font-size:27px;font-weight:680;letter-spacing:-.5px;line-height:1.1}
  .fc-cap{color:var(--muted);font-size:12px;margin-top:2px}
  .fc-cap b{font-weight:600}
  .fc-cap b.ok{color:var(--ok)}.fc-cap b.warm{color:var(--warm)}.fc-cap b.over{color:var(--over)}
  @media (max-width:700px){header{flex-wrap:wrap}.headline{display:none}main{padding:12px}
    .hero-chips{margin-left:0}}
</style></head>
<body>
<header>
  <div class="brand"><span class="dot"></span>Copilot TokenMeter</div>
  <div class="headline">%s</div>
  <div class="spacer"></div>
  <div class="meta">%s</div>
  <button class="theme" type="button" onclick="tmToggleTheme()" title="Thema wisselen" aria-label="Thema wisselen"><span class="sun">&#9728;</span><span class="moon">&#9790;</span></button>
</header>
<main>%s</main>
<footer>automatisch verversen elke %ds · bron: GitHub API · verbruik = buitenring, tijd = binnenring</footer>
<script>
(function () {
  function refresh() {
    fetch("/", {cache: "no-store"}).then(function (r) {
      if (!r.ok) return null;
      return r.text();
    }).then(function (text) {
      if (!text) return;
      var doc = new DOMParser().parseFromString(text, "text/html");
      document.title = doc.title;
      document.querySelector("link[rel=icon]").href = doc.querySelector("link[rel=icon]").getAttribute("href");
      document.querySelector("header").innerHTML = doc.querySelector("header").innerHTML;
      document.querySelector("main").innerHTML = doc.querySelector("main").innerHTML;
    }).catch(function () {});
  }
  setInterval(refresh, %d);
})();
</script>
<script>function tmToggleTheme(){var t=document.documentElement.getAttribute("data-theme")==="light"?"dark":"light";document.documentElement.setAttribute("data-theme",t);localStorage.setItem("tm-theme",t)}</script>
</body></html>""" % (title, icon_pct, icon_color, html.escape(headline), gen, body, REFRESH_SECONDS, REFRESH_SECONDS * 1000)


def favicon_svg(pct, color):
    if color == "stop":
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<polygon points="22,3 42,3 61,22 61,42 42,61 22,61 3,42 3,22" fill="#dc2626" '
            'stroke="#ffffff" stroke-width="4" stroke-linejoin="round"/>'
            '<rect x="14" y="28" width="36" height="8" rx="2" fill="#ffffff"/>'
            '</svg>'
        )
    if color == "warn":
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<polygon points="32,4 61,56 3,56" fill="#f59e0b" stroke="#f59e0b" stroke-width="4" stroke-linejoin="round"/>'
            '<rect x="28" y="22" width="8" height="20" rx="2" fill="#000000"/>'
            '<circle cx="32" cy="48" r="4.5" fill="#000000"/>'
            '</svg>'
        )
    col = {"red": "#f87171", "warm": "#fbbf24", "green": "#4ade80"}.get(color, "#4ade80")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<circle cx="32" cy="32" r="22" fill="none" stroke="#4a1d28" stroke-width="16"/>'
        '<circle cx="32" cy="32" r="22" fill="none" stroke="%s" stroke-width="16" '
        'stroke-dasharray="%.1f 138.2" transform="rotate(-90 32 32)"/>'
        '</svg>'
    ) % (col, 138.2 * max(0, min(100, pct)) / 100)


TOKEN_FORM = (
    '<form method="post" action="/token" class="tokenform">'
    '<div class="c-sub">Token verlopen of ongeldig? Plak een nieuw token (wordt alleen opgeslagen, nooit getoond):</div>'
    '<input type="password" name="token" autocomplete="off" required placeholder="github_pat_..." '
    'style="width:100%%;margin-top:8px;padding:8px 10px;background:#101418;color:var(--txt);'
    'border:1px solid var(--line);border-radius:8px">'
    '<button type="submit" style="margin-top:8px;padding:6px 14px;background:#101418;color:var(--txt);'
    'border:1px solid var(--line);border-radius:8px;cursor:pointer">Opslaan</button>'
    '</form>'
)


class Handler(BaseHTTPRequestHandler):
    def _authorized(self):
        expected = read_password()
        if not expected:
            return False
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        _, _, given = decoded.partition(":")
        return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))

    def _deny(self):
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Copilot TokenMeter"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/favicon.svg":
            q = urllib.parse.parse_qs(parsed.query)
            try:
                pct = int(float(q.get("p", ["0"])[0]))
            except ValueError:
                pct = 0
            payload = favicon_svg(pct, q.get("c", ["green"])[0]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(payload)
            return
        if not self._authorized():
            self._deny()
            return
        if parsed.path == "/api/usage":
            payload = json.dumps(collect(), indent=2).encode("utf-8")
            ctype = "application/json"
        elif self.path == "/":
            payload = render(collect()).encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if not self._authorized():
            self._deny()
            return
        if urllib.parse.urlparse(self.path).path != "/token":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(min(length, 10000)).decode("utf-8", "replace"))
        token = (form.get("token", [""])[0] or "").strip()
        if token:
            os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
            with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(token + "\n")
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    import traceback
    LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.log")

    def log(msg):
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"), msg))

    def bind_tailscale():
        while True:
            try:
                srv = ThreadingHTTPServer((TAILSCALE_IP, PORT), Handler)
                log("luistert op %s:%d (Tailscale)" % (TAILSCALE_IP, PORT))
                srv.serve_forever()
                return
            except OSError as e:
                time.sleep(30)

    log("start")
    try:
        threading.Thread(target=sampler, daemon=True).start()
        threading.Thread(target=bind_tailscale, daemon=True).start()
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
        log("luistert op %s:%d" % (HOST, PORT))
        srv.serve_forever()
    except BaseException:
        log("gestopt door fout:\n" + traceback.format_exc())
        raise
