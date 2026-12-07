#!/usr/bin/env python3
"""Virtuelles Depot: Kurse holen, Kaeufe/Verkaeufe ausfuehren.

Befehle:
  python scripts/depot.py update                       Kurse + Verlauf aktualisieren
  python scripts/depot.py order "KAUF | 500 | Apple"    Kaufen (Betrag in Euro)
  python scripts/depot.py order "VERKAUF | 200 | AAPL"  Verkaufen (Betrag in Euro)
  python scripts/depot.py order "VERKAUF | alles | AAPL"
  python scripts/depot.py reset 10000                   Depot neu starten
Optional: --by claude   (wer den Auftrag gegeben hat)
"""
import json
import re
import sys
from datetime import datetime, date
from zoneinfo import ZoneInfo
from pathlib import Path

import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DEPOT = DATA / "depot.json"
PRICES = DATA / "prices.json"
HISTORY = DATA / "history.json"
RESULT = DATA / "last_result.txt"

BERLIN = ZoneInfo("Europe/Berlin")

# Feste Kuerzel fuer Dinge, die die Yahoo-Suche schlecht findet
ALIASES = {
    "gold": "4GLD.DE",
    "xetra-gold": "4GLD.DE",
    "silber": "SI=F",
    "silver": "SI=F",
    "platin": "PL=F",
    "palladium": "PA=F",
    "bitcoin": "BTC-EUR",
    "btc": "BTC-EUR",
    "ethereum": "ETH-EUR",
    "eth": "ETH-EUR",
    "solana": "SOL-EUR",
    "xrp": "XRP-EUR",
    "msci world": "EUNL.DE",
    "all-world": "VWCE.DE",
    "ftse all-world": "VWCE.DE",
    "s&p 500": "SXR8.DE",
    "sp500": "SXR8.DE",
    "s&p500": "SXR8.DE",
    "nasdaq": "EXXT.DE",
    "nasdaq 100": "EXXT.DE",
    "emerging markets": "IS3N.DE",
}
NICE_NAMES = {"SI=F": "Silber (Unze)", "PL=F": "Platin (Unze)", "PA=F": "Palladium (Unze)",
              "GC=F": "Gold (Unze)", "4GLD.DE": "Xetra-Gold (1 Gramm)"}
OK_TYPES = {"EQUITY", "ETF", "MUTUALFUND", "CRYPTOCURRENCY"}
GERMAN_EX = ["GER", "FRA", "STU", "MUN", "DUS", "BER", "HAM"]
ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def now():
    return datetime.now(BERLIN)


def load(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def new_depot(start=10000.0):
    return {"setup": False, "start": float(start), "deposits": float(start), "fee": 1.0, "cash": float(start),
            "created": now().strftime("%Y-%m-%d"), "positions": {}, "trades": [],
            "plan": {"rate": 0, "day": 1, "alloc": [], "next": None}}


def add_month(d, day):
    y, m = d.year + (d.month // 12), d.month % 12 + 1
    import calendar
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def buy(depot, sym, q, amount, fee, by):
    shares = amount / q["price"]
    p = depot["positions"].setdefault(sym, {"name": q["name"], "shares": 0.0, "invested": 0.0, "fees": 0.0})
    p["shares"] = round(p["shares"] + shares, 8)
    p["invested"] = round(p["invested"] + amount, 2)
    p["fees"] = round(p.get("fees", 0) + fee, 2)
    depot["cash"] = round(depot["cash"] - amount - fee, 2)
    depot["trades"].append({"date": now().strftime("%Y-%m-%d %H:%M"), "side": "buy", "symbol": sym, "name": q["name"],
                            "eur": round(amount, 2), "shares": round(shares, 8), "price": round(q["price"], 4),
                            "fee": fee, "by": by})
    return shares


def run_plan(depot, quotes):
    """Sparplan ausfuehren, wenn faellig (auch mehrere Monate nachholen)."""
    plan = depot.get("plan") or {}
    msgs = []
    if not depot.get("setup") or not plan.get("next"):
        return msgs
    today = now().date()
    nxt = date.fromisoformat(plan["next"])
    while nxt <= today:
        rate = float(plan["rate"])
        depot["cash"] = round(depot["cash"] + rate, 2)
        depot["deposits"] = round(depot.get("deposits", depot["start"]) + rate, 2)
        depot["trades"].append({"date": now().strftime("%Y-%m-%d %H:%M"), "side": "in", "symbol": "", "name": "Sparrate eingezahlt",
                                "eur": rate, "shares": 0, "price": 0, "fee": 0, "by": "sparplan"})
        for a in plan.get("alloc", []):
            amt = round(float(a["eur"]) if a.get("eur") else rate * float(a.get("pct", 0)) / 100, 2)
            q = quotes.get(a["s"])
            if amt > 0 and q and amt <= depot["cash"] + 1e-9:
                buy(depot, a["s"], q, amt, 0.0, "sparplan")
        msgs.append(f"Sparplan {nxt}: {rate:.2f} EUR")
        nxt = add_month(nxt, int(plan.get("day", 1)))
    plan["next"] = nxt.isoformat()
    return msgs


_fx = {}


def eur_rate(cur):
    """Wie viel Fremdwaehrung gibt es fuer 1 Euro."""
    if cur in ("EUR", None):
        return 1.0
    if cur not in _fx:
        h = yf.Ticker(f"EUR{cur}=X").history(period="5d")
        if h.empty:
            raise RuntimeError(f"Kein Wechselkurs fuer {cur}")
        _fx[cur] = float(h["Close"].iloc[-1])
    return _fx[cur]


def quote(sym):
    """Aktueller Kurs in Euro + Infos."""
    t = yf.Ticker(sym)
    h = t.history(period="7d")
    if h.empty:
        raise RuntimeError(f"Keine Kurse fuer {sym}")
    m = t.history_metadata or {}
    cur = m.get("currency") or "EUR"
    div = 1.0
    if cur in ("GBp", "GBX"):
        cur, div = "GBP", 100.0
    elif cur == "ZAc":
        cur, div = "ZAR", 100.0
    elif cur == "ILA":
        cur, div = "ILS", 100.0
    rate = eur_rate(cur)
    closes = [float(x) for x in h["Close"].dropna()]
    price = closes[-1] / div / rate
    prev = (closes[-2] / div / rate) if len(closes) > 1 else price
    cat = {c["s"]: c["n"] for c in load(DATA / "catalog.json", [])}
    name = cat.get(sym) or NICE_NAMES.get(sym) or m.get("longName") or re.sub(r"\s{2,}\S{1,3}$", "", m.get("shortName") or "").strip() or sym
    return {"name": name, "type": m.get("instrumentType", ""), "currency": cur,
            "price": round(price, 6), "prev": round(prev, 6)}


def resolve(query):
    """Name, Kuerzel oder ISIN -> Yahoo-Kuerzel."""
    q = query.strip()
    if not q:
        raise RuntimeError("Kein Name angegeben")
    if q.lower() in ALIASES:
        return ALIASES[q.lower()]
    for c in load(DATA / "catalog.json", []):
        if q.lower() in (c["n"].lower(), c["k"].lower(), c["s"].lower()):
            return c["s"]
    up = q.upper()
    isin = bool(ISIN_RE.match(up))
    # Direktes Kuerzel probieren (z.B. AAPL, SAP.DE, BTC-EUR)
    if not isin and " " not in q and len(q) <= 12:
        try:
            quote(up)
            return up
        except Exception:
            pass
    res = [r for r in yf.Search(q, max_results=10).quotes
           if r.get("quoteType") in OK_TYPES and r.get("symbol")]
    if not res:
        raise RuntimeError(f"Nichts gefunden fuer '{q}'")
    first = res[0]
    # Deutsche Boerse bevorzugen, wenn es dasselbe Papier ist (Euro-Kurs wie bei Scalable)
    for ex in GERMAN_EX:
        for r in res:
            same = r.get("quoteType") == first.get("quoteType") and (
                isin or (r.get("longname") or r.get("shortname")) == (first.get("longname") or first.get("shortname")))
            if r.get("exchange") == ex and same:
                return r["symbol"]
    return first["symbol"]


def parse_amount(s):
    s = s.strip().lower().replace("€", "").replace("eur", "").strip()
    if s in ("alles", "all", "alle"):
        return "all"
    s = s.replace(".", "").replace(",", ".") if "," in s else s
    v = float(s)
    if v <= 0:
        raise RuntimeError("Betrag muss groesser als 0 sein")
    return v


def order(depot, prices, text, by):
    parts = [p.strip() for p in text.split("|")]
    if len(parts) != 3:
        raise RuntimeError("Format: KAUF | 500 | Apple")
    side = parts[0].upper()
    if side not in ("KAUF", "VERKAUF"):
        raise RuntimeError("Erstes Wort muss KAUF oder VERKAUF sein")
    amount = parse_amount(parts[1])
    fee = depot["fee"]
    pos = depot["positions"]

    if side == "KAUF":
        if amount == "all":
            amount = round(depot["cash"] - fee, 2)
        sym = resolve(parts[2])
        q = quote(sym)
        if amount + fee > depot["cash"] + 1e-9:
            raise RuntimeError(f"Zu wenig Geld. Frei: {depot['cash']:.2f} EUR (plus 1 EUR Gebuehr)")
        shares = buy(depot, sym, q, amount, fee, by)
        msg = f"Gekauft: {q['name']} ({sym}) fuer {amount:.2f} EUR, {shares:.6f} Stueck zu {q['price']:.2f} EUR. Gebuehr 1 EUR."
    else:
        sym = resolve(parts[2])
        if sym not in pos:
            # Name passt evtl. zu einer Position im Depot
            hit = [s for s, p in pos.items() if parts[2].lower() in p["name"].lower() or parts[2].upper() == s]
            if not hit:
                raise RuntimeError(f"{parts[2]} ist nicht im Depot")
            sym = hit[0]
        q = quote(sym)
        p = pos[sym]
        value = p["shares"] * q["price"]
        if amount == "all" or amount >= value - 0.01:
            amount, shares = value, p["shares"]
        else:
            shares = amount / q["price"]
        part = shares / p["shares"]
        cost = p["invested"] * part
        p["shares"] = round(p["shares"] - shares, 8)
        p["invested"] = round(p["invested"] - cost, 2)
        depot["cash"] = round(depot["cash"] + amount - fee, 2)
        gain = amount - cost
        if p["shares"] <= 1e-7:
            del pos[sym]
        msg = (f"Verkauft: {q['name']} ({sym}) fuer {amount:.2f} EUR, {shares:.6f} Stueck zu {q['price']:.2f} EUR. "
               f"Gewinn/Verlust: {gain:+.2f} EUR. Gebuehr 1 EUR.")

    if side == "VERKAUF":
        depot["trades"].append({
            "date": now().strftime("%Y-%m-%d %H:%M"), "side": "sell",
            "symbol": sym, "name": q["name"], "eur": round(amount, 2), "shares": round(shares, 8),
            "price": round(q["price"], 4), "fee": fee, "by": by})
    prices.setdefault("quotes", {})[sym] = q
    return msg


def batch_quotes(cat):
    """Kurse fuer viele Kuerzel auf einmal (Katalog)."""
    syms = [c["s"] for c in cat]
    df = yf.download(syms, period="7d", group_by="ticker", progress=False, auto_adjust=False, threads=True)
    out = {}
    for c in cat:
        try:
            closes = [float(x) for x in df[c["s"]]["Close"].dropna()]
            if not closes:
                continue
            rate = eur_rate(c.get("cur") or "EUR")
            price = closes[-1] / rate
            prev = closes[-2] / rate if len(closes) > 1 else price
            out[c["s"]] = {"name": c["n"], "type": c["c"], "currency": c.get("cur"), "price": round(price, 6), "prev": round(prev, 6)}
        except Exception:
            pass
    return out


ACCOUNTS = DATA / "accounts.json"


def accounts():
    acc = load(ACCOUNTS, None)
    return acc if acc else [{"id": "main", "name": "Hauptdepot"}]


def dpath(acc_id):
    return DEPOT if acc_id == "main" else DATA / f"depot-{acc_id}.json"


def hpath(acc_id):
    return HISTORY if acc_id == "main" else DATA / f"history-{acc_id}.json"


def get_quotes(prices, need):
    errors = []
    cat = load(DATA / "catalog.json", [])
    quotes = batch_quotes(cat) if cat else {}
    for sym in need - set(quotes):
        try:
            quotes[sym] = quote(sym)
        except Exception as e:  # alten Kurs behalten
            errors.append(f"{sym}: {e}")
            if sym in prices.get("quotes", {}):
                quotes[sym] = prices["quotes"][sym]
    prices["quotes"] = quotes
    prices["updated"] = now().strftime("%Y-%m-%d %H:%M")
    prices["errors"] = errors
    return quotes, errors


def need_of(depot):
    return set(depot["positions"]) | {a["s"] for a in (depot.get("plan") or {}).get("alloc", [])}


def finish(depot, history, quotes):
    """Sparplan ausfuehren + Tageswert in den Verlauf schreiben."""
    plan_msgs = run_plan(depot, quotes)
    total = depot["cash"] + sum(p["shares"] * quotes[s]["price"] for s, p in depot["positions"].items() if s in quotes)
    day = now().strftime("%Y-%m-%d")
    history = [h for h in history if h["d"] != day]
    history.append({"d": day, "v": round(total, 2), "e": round(depot.get("deposits", depot["start"]), 2)})
    return history, total, plan_msgs


def update_all(prices):
    accs = accounts()
    deps = {a["id"]: load(dpath(a["id"]), None) or new_depot() for a in accs}
    need = set().union(*[need_of(d) for d in deps.values()])
    quotes, errors = get_quotes(prices, need)
    parts = []
    for a in accs:
        d = deps[a["id"]]
        hist, total, pm = finish(d, load(hpath(a["id"]), []), quotes)
        save(dpath(a["id"]), d)
        save(hpath(a["id"]), hist)
        parts.append(f"{a['name']}: {total:.2f} EUR" + (" (" + "; ".join(pm) + ")" if pm else ""))
    msg = "Aktualisiert. " + " | ".join(parts)
    if errors:
        msg += f" (Fehler: {'; '.join(errors)})"
    return msg


def chart_name(sym):
    return re.sub(r"[^A-Za-z0-9.-]", "_", sym) + ".json"


def charts(depot, only=None):
    """Kursverlauf (5 Jahre, taeglich, in Euro) fuer Katalog, Positionen und schon angefragte Werte."""
    import pandas as pd
    cat = load(DATA / "catalog.json", [])
    cur = {c["s"]: c.get("cur") or "EUR" for c in cat}
    have = []
    meta = load(DATA / "charts_index.json", {})
    held = [s for a in accounts() for s in (load(dpath(a["id"]), None) or {"positions": {}})["positions"]]
    syms = only or list(dict.fromkeys([c["s"] for c in cat] + held + list(meta)))
    for s in syms:
        if s not in cur:
            try:
                cur[s] = (yf.Ticker(s).history_metadata or {}).get("currency") or "EUR"
            except Exception:
                cur[s] = "EUR"
    df = yf.download(syms, period="5y", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=True)
    fx = {}
    for c in set(cur.values()) - {"EUR"}:
        base = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}.get(c, c)
        f = yf.download(f"EUR{base}=X", period="5y", interval="1d", progress=False, auto_adjust=False)["Close"]
        if isinstance(f, pd.DataFrame):
            f = f.iloc[:, 0]
        fx[c] = (f, 100.0 if c in ("GBp", "GBX", "ZAc", "ILA") else 1.0)
    out = DATA / "charts"
    out.mkdir(exist_ok=True)
    n = 0
    for s in syms:
        try:
            c = df[s]["Close"].dropna()
            if c.empty:
                continue
            if cur[s] in fx:
                f, div = fx[cur[s]]
                f = f.reindex(c.index.tz_localize(None) if c.index.tz is not None else c.index, method="ffill").bfill()
                c = pd.Series(c.values / f.values / div, index=c.index)
            rows = [f'["{i.strftime("%Y-%m-%d")}",{float(v):.6g}]' for i, v in c.items() if v == v]
            (out / chart_name(s)).write_text("[\n" + ",\n".join(rows) + "\n]\n", encoding="utf-8")
            meta[s] = 1
            n += 1
        except Exception as e:
            print("Chart-Fehler", s, e)
    if only and len(syms) == 1:
        # yf.download mit einem Wert liefert keine Gruppen-Spalten -> oben schon behandelt
        pass
    save(DATA / "charts_index.json", meta)
    if only and n == 0:
        raise RuntimeError(f"Kein Verlauf fuer {', '.join(only)} gefunden")
    return f"{n} Kursverlaeufe gespeichert"


UNIVERSE_EX = [  # (Boerse, Mindest-Boersenwert) - Reihenfolge = Vorrang bei Doppelten
    ("GER", 0), ("NMS", 1e8), ("NYQ", 1e8), ("NGM", 1e8), ("NCM", 1e8), ("ASE", 1e8),
    ("PAR", 2e8), ("AMS", 2e8), ("EBS", 2e8), ("MIL", 2e8), ("MCE", 2e8), ("BRU", 2e8), ("LIS", 2e8),
    ("HEL", 2e8), ("STO", 2e8), ("CPH", 2e8), ("OSL", 2e8), ("LSE", 2e8), ("TOR", 5e8), ("ASX", 5e8),
    ("JPX", 2e9), ("HKG", 2e9), ("KSC", 2e9), ("TAI", 2e9)]


def norm_name(n):
    n = re.sub(r"[^a-z0-9 ]", " ", (n or "").lower())
    n = re.sub(r"\b(inc|corp|corporation|co|ltd|limited|plc|ag|se|sa|nv|n v|as|asa|ab|oyj|spa|s p a|pbc|reit|holdings?|group|the|class [a-z]|cl [a-z])\b", " ", n)
    return " ".join(n.split())


def universe(path):
    """Fast alle Aktien der grossen Boersen (Name + Kurs in Euro)."""
    from yfinance import EquityQuery as Q
    cat = load(DATA / "catalog.json", [])
    seen_sym = {c["s"] for c in cat}
    seen_name = {norm_name(c.get("ln") or c["n"]) for c in cat if c["c"] == "Aktie"}
    rows = []
    for ex, mc in UNIVERSE_EX:
        q = Q("and", [Q("eq", ["exchange", ex]), Q("gt", ["intradaymarketcap", mc])]) if mc else Q("eq", ["exchange", ex])
        off = 0
        while True:
            try:
                r = yf.screen(q, size=250, offset=off, sortField="intradaymarketcap", sortAsc=False)
            except Exception as e:
                print("Screen-Fehler", ex, off, e)
                break
            qs = r.get("quotes") or []
            for x in qs:
                sym, cur = x.get("symbol"), x.get("currency") or "EUR"
                price, prev = x.get("regularMarketPrice"), x.get("regularMarketPreviousClose")
                name = x.get("longName") or re.sub(r"\s{2,}\S{1,3}$", "", x.get("shortName") or "").strip()
                if not sym or not price or not name or x.get("quoteType") != "EQUITY" or sym in seen_sym:
                    continue
                key = norm_name(name)
                if key in seen_name:
                    continue
                div = 100.0 if cur in ("GBp", "GBX", "ZAc", "ILA") else 1.0
                base = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}.get(cur, cur)
                try:
                    rate = eur_rate(base)
                except Exception:
                    continue
                seen_sym.add(sym)
                seen_name.add(key)
                mcap = (x.get("marketCap") or 0) / div / rate
                rows.append([sym, name, base, float(f"{price / div / rate:.6g}"), float(f"{(prev or price) / div / rate:.6g}"), mcap])
            off += len(qs)
            if not qs or off >= (r.get("total") or 0):
                break
    rows.sort(key=lambda r: -r[5])
    out = [r[:5] for r in rows]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n]\n", encoding="utf-8")
    return f"{len(out)} Aktien gespeichert"


def main():
    args = sys.argv[1:]
    by, acc = "seite", "main"
    for flag in ("--by", "--konto"):
        if flag in args:
            i = args.index(flag)
            if flag == "--by":
                by = args[i + 1]
            else:
                acc = args[i + 1]
            del args[i:i + 2]
    if not args:
        print(__doc__)
        return 1
    DATA.mkdir(exist_ok=True)
    prices = load(PRICES, {"quotes": {}})
    cmd = args[0]
    try:
        if cmd == "universe":
            msg = universe(args[1])
            print(msg)
            return 0
        if cmd in ("charts", "chart"):
            msg = charts(None, [args[1]] if cmd == "chart" else None)
            RESULT.write_text(msg + "\n", encoding="utf-8")
            print(msg)
            return 0
        if cmd == "order":
            text = args[1]
            parts = [x.strip() for x in text.split("|")]
            if len(parts) == 4:  # KAUF | 500 | Apple | konto-id
                acc, text = parts[3] or "main", " | ".join(parts[:3])
        if acc not in {a["id"] for a in accounts()}:
            raise RuntimeError(f"Depot '{acc}' gibt es nicht")
        if cmd == "reset":
            save(dpath(acc), new_depot(float(args[1]) if len(args) > 1 else 10000))
            save(hpath(acc), [])
            msg = "Depot neu gestartet."
        elif cmd == "order":
            depot = load(dpath(acc), None) or new_depot()
            msg = order(depot, prices, text, by)
            save(dpath(acc), depot)
        elif cmd != "update":
            raise RuntimeError(f"Unbekannter Befehl: {cmd}")
        umsg = update_all(prices)
        if cmd == "update":
            msg = umsg
        ok = True
    except Exception as e:
        msg, ok = f"Fehler: {e}", False
    if ok:
        save(PRICES, prices)
    RESULT.write_text(msg + "\n", encoding="utf-8")
    print(msg)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
