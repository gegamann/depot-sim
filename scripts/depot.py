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
from datetime import datetime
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
    return {"start": float(start), "fee": 1.0, "cash": float(start),
            "created": now().strftime("%Y-%m-%d"), "positions": {}, "trades": []}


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
    name = NICE_NAMES.get(sym) or m.get("longName") or m.get("shortName") or sym
    return {"name": name, "type": m.get("instrumentType", ""), "currency": cur,
            "price": round(price, 6), "prev": round(prev, 6)}


def resolve(query):
    """Name, Kuerzel oder ISIN -> Yahoo-Kuerzel."""
    q = query.strip()
    if not q:
        raise RuntimeError("Kein Name angegeben")
    if q.lower() in ALIASES:
        return ALIASES[q.lower()]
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
        shares = amount / q["price"]
        p = pos.setdefault(sym, {"name": q["name"], "shares": 0.0, "invested": 0.0, "fees": 0.0})
        p["shares"] = round(p["shares"] + shares, 8)
        p["invested"] = round(p["invested"] + amount, 2)
        p["fees"] = round(p.get("fees", 0) + fee, 2)
        depot["cash"] = round(depot["cash"] - amount - fee, 2)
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

    depot["trades"].append({
        "date": now().strftime("%Y-%m-%d %H:%M"), "side": "buy" if side == "KAUF" else "sell",
        "symbol": sym, "name": q["name"], "eur": round(amount, 2), "shares": round(shares, 8),
        "price": round(q["price"], 4), "fee": fee, "by": by})
    prices.setdefault("quotes", {})[sym] = q
    return msg


def update(depot, prices, history):
    quotes, errors = {}, []
    for sym in list(depot["positions"]):
        try:
            quotes[sym] = quote(sym)
        except Exception as e:  # alten Kurs behalten
            errors.append(f"{sym}: {e}")
            if sym in prices.get("quotes", {}):
                quotes[sym] = prices["quotes"][sym]
    prices["quotes"] = quotes
    prices["updated"] = now().strftime("%Y-%m-%d %H:%M")
    prices["errors"] = errors
    total = depot["cash"] + sum(p["shares"] * quotes[s]["price"] for s, p in depot["positions"].items() if s in quotes)
    day = now().strftime("%Y-%m-%d")
    history = [h for h in history if h["d"] != day]
    history.append({"d": day, "v": round(total, 2)})
    return history, f"Aktualisiert. Depotwert: {total:.2f} EUR" + (f" (Fehler: {'; '.join(errors)})" if errors else "")


def main():
    args = sys.argv[1:]
    by = "seite"
    if "--by" in args:
        i = args.index("--by")
        by = args[i + 1]
        del args[i:i + 2]
    if not args:
        print(__doc__)
        return 1
    DATA.mkdir(exist_ok=True)
    depot = load(DEPOT, None) or new_depot()
    prices = load(PRICES, {"quotes": {}})
    history = load(HISTORY, [])
    cmd = args[0]
    try:
        if cmd == "reset":
            depot = new_depot(float(args[1]) if len(args) > 1 else 10000)
            prices, history = {"quotes": {}}, []
            msg = f"Depot neu gestartet mit {depot['start']:.2f} EUR."
        elif cmd == "order":
            msg = order(depot, prices, args[1], by)
        elif cmd != "update":
            raise RuntimeError(f"Unbekannter Befehl: {cmd}")
        history, umsg = update(depot, prices, history)
        if cmd == "update":
            msg = umsg
        ok = True
    except Exception as e:
        msg, ok = f"Fehler: {e}", False
    if ok:
        save(DEPOT, depot)
        save(PRICES, prices)
        save(HISTORY, history)
    RESULT.write_text(msg + "\n", encoding="utf-8")
    print(msg)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
