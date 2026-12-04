# Virtuelles Depot – Regeln für Claude

Das ist ein **virtuelles** Depot mit Spielgeld. Daten liegen in `data/`.

## Wichtigste Regel
- **Nie** etwas kaufen, verkaufen oder zurücksetzen, ohne dass der Nutzer es **ausdrücklich bestätigt** hat.
- Ablauf: Nutzer sagt z. B. „kauf 300 € Apple“ → Claude fasst kurz zusammen (was, wie viel, Gebühr, freies Bargeld) und **fragt nach**. Erst nach „Ja“ / „mach“ ausführen.
- Analysen, Tipps und Fragen beantworten ist ohne Bestätigung erlaubt.

## Auftrag ausführen (nach Bestätigung)
```bash
pip install -q yfinance
git pull --rebase
python scripts/depot.py order "KAUF | 300 | Apple" --by claude
python scripts/depot.py order "VERKAUF | 100 | AAPL" --by claude
python scripts/depot.py order "VERKAUF | alles | AAPL" --by claude
python scripts/depot.py update
python scripts/depot.py reset 10000      # nur auf ausdrücklichen Wunsch
git add data && git commit -m "Depot: <was passiert ist>" && git push
```
- Das Skript braucht Zugriff auf Yahoo Finance (query1/query2.finance.yahoo.com, fc.yahoo.com).
- Wenn Yahoo blockiert ist: Auftrag stattdessen als GitHub-Issue anlegen (Titel wie oben, z. B. `KAUF | 300 | Apple`). Die Action führt ihn aus.
- Nach dem Auftrag: Ergebnis aus `data/last_result.txt` kurz melden.

## Aufbau
- `index.html` – Webseite (GitHub Pages), liest `data/*.json` von raw.githubusercontent.com
- `scripts/depot.py` – Kurse holen, Aufträge ausführen
- `.github/workflows/depot.yml` – läuft 2× am Tag + bei jedem neuen Issue `KAUF …` / `VERKAUF …` / `UPDATE`
- Gebühr: 1 € pro Auftrag. Keine Steuern, keine Dividenden.

## Stil
Nutzer: 18, Lese-Rechtschreibstörung. Kurze, klare Sätze auf Deutsch. Große Schrift auf Seiten.
