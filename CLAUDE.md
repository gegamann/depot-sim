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

## Mehrere Depots
- `data/accounts.json`: Liste `{id, name}`. Fehlt die Datei, gibt es nur `main` = „Hauptdepot“.
- Dateien: `main` → `depot.json` / `history.json`, sonst `depot-<id>.json` / `history-<id>.json`.
- Skript: `--konto <id>` (Standard `main`), z. B. `python scripts/depot.py order "KAUF | 300 | Apple" --konto nur-etfs-ab12 --by claude`. Im Issue-Titel als 4. Teil: `KAUF | 300 | Apple | <id>`.
- Vor einem Auftrag immer klären, **in welchem Depot**.
- `update` aktualisiert alle Depots auf einmal.

## Sparplan
- Steht in der Depot-Datei unter `plan`: `rate` (€/Monat), `day` (1 oder 15), `alloc` (Liste `{s: Kürzel, pct: Prozent}`), `next` (nächstes Datum).
- Die Action führt ihn automatisch aus (ohne Gebühr). Änderungen am Sparplan nur nach Bestätigung, dann `plan` in `depot.json` bearbeiten.
- `deposits` = alles Eingezahlte (Startkapital + Sparraten). Gewinn = Depotwert − deposits.

## Aufbau
- `index.html` – Webseite (GitHub Pages, dunkel). Kauft direkt über die GitHub-API mit einem Schlüssel, der nur im Browser des Nutzers liegt. Liest `data/*.json`.
- `data/catalog.json` – ca. 68 Werte für die Auswahl (ETFs, Aktien, Krypto, Rohstoffe). Neue Einträge: `{s, n, k, c, cur}`.
- Zweig `kurse`: `universe.json` mit ca. 14.700 Aktien (Kürzel, Name, Währung, Kurs €, Vortag €). Wird stündlich von der Action **überschrieben** (force-push), damit das Repo nicht wächst.
- `data/charts/*.json` – Kursverlauf 5 Jahre. Fehlt einer: Issue `CHART | KÜRZEL` oder `python scripts/depot.py chart KÜRZEL`.
- `scripts/depot.py` – Kurse holen, Aufträge ausführen (`update`, `order`, `charts`, `chart`, `universe`, `reset`)
- `.github/workflows/depot.yml` – läuft Mo–Fr stündlich, am Wochenende 2× + bei jedem neuen Issue `KAUF …` / `VERKAUF …` / `CHART …` / `UPDATE`
- Gebühr: 1 € pro Einzelauftrag, Sparplan kostenlos. Keine Steuern, keine Dividenden.

## Stil
Nutzer: 18, Lese-Rechtschreibstörung. Kurze, klare Sätze auf Deutsch. Große Schrift auf Seiten.
