# Tutorial: Erste Schritte mit rdmo-questionary-tui

> **Lernziel:** Sie starten die TUI gegen eine laufende RDMO-Instanz, prüfen
> den Installationsstatus, sehen sich einen Fragebogen **vor** der Installation
> an, installieren die OEP-Variante, prüfen das Ergebnis in RDMO — und räumen
> wieder auf. Dauer: ca. 10 Minuten.
>
> **Voraussetzungen:** Eine laufende lokale RDMO-Instanz unter
> `infrastructure/Servers/rdmo-app` (mit `env/`-Virtualenv) und das Paket im
> äußeren Environment installiert (siehe [Architektur](../explanation/architecture.md)).
> Admin-Zugang zur RDMO-Weboberfläche zum Gegenprüfen.

---

## Schritt 1 — Instanz prüfen und TUI starten

Prüfen Sie zunächst, ob die Instanz gefunden wird:

```sh
cd /Users/ot2661/Documents/01_dev/edo-fresh
rdmo-questionary-tui list
```

Erwartete Ausgabe (sinngemäß):

```
RDMO instance: /Users/ot2661/Documents/01_dev/edo-fresh/infrastructure/Servers/rdmo-app
- oep         Pigeon: OEP Catalog              INSTALLED | not installed
- kit         Pigeon: KIT Publication Catalog  …
- dublin-core Pigeon: Dublin-Core Catalog      …
```

Falls die Instanz nicht automatisch gefunden wird: `--rdmo-app
infrastructure/Servers/rdmo-app` mitgeben (Details: [CLI-Referenz](../reference/cli.md)).

Starten Sie dann die interaktive Oberfläche:

```sh
rdmo-questionary-tui tui
```

## Schritt 2 — Die TUI kennenlernen

Sie sehen die Variantenliste. Die wichtigsten Tasten:

| Taste | Aktion |
|---|---|
| `p` | **Preview** der markierten Variante (liest nur die XML-Quellen) |
| `enter` | markierte Variante **installieren** |
| `r` | markierte Variante **entfernen** (mit Bestätigungsdialog) |
| `d` | DOI in einen installierten Katalog „droppen“ |
| `t` | Transformations-Registry (linkml-map-Specs) |
| `s` | gemeinsames Seed-Projekt anlegen (idempotent) |
| `x` | Exporter-Verwaltung |
| `F5` | Installationsstatus auffrischen |
| `q` | beenden |

## Schritt 3 — Ansehen vor dem Anfassen (Preview)

Drücken Sie **`p`** auf der Variante `oep`. Sie erhalten die Struktur
**Katalog → Sektionen → Seiten → Fragen → Attribute/Optionen**, gerendert aus
den XML-Quellen — **ohne** etwas in RDMO zu verändern. So können Sie vor der
Installation prüfen, was passieren wird.

Beenden Sie die Vorschau mit `escape`.

## Schritt 4 — OEP installieren

Markieren Sie `oep` und drücken Sie **`enter`**. Das Paket importiert die
XML-Artefakte in fester Reihenfolge
(`attributes → options → sections → catalog`) in die RDMO-Instanz und meldet
das Ergebnis. Mit `F5` frischen Sie den Installationsstatus auf — `oep` sollte
nun als installiert erscheinen.

## Schritt 5 — Ergebnis in RDMO gegenprüfen

Öffnen Sie die RDMO-Weboberfläche (z. B. `http://127.0.0.1:8000`) als
Admin: unter **Administration → Questionnaires** finden Sie jetzt den
**OEP-Katalog** mit seinen Sektionen (Publication Target, Instrument
Identification, Dataset Description).

## Schritt 6 — Aufräumen (variante-genau entfernen)

Zurück in der TUI: `r` auf `oep` → Bestätigung mit **Yes**. Das Entfernen ist
**variante-genau**: es löscht genau die Artefakte dieser Variante und niemals
fremde Daten. Prüfen Sie in RDMO nach, dass der Katalog weg ist.

---

## Was Sie gelernt haben

- `list` zeigt Status, die TUI ist die interaktive Hülle derselben Maschinerie.
- **Preview vor Installation** — nichts passiert unangekündigt.
- Installation folgt einer festen Importreihenfolge; Entfernen ist variante-genau.

## Nächste Schritte

- Einen DOI in einen installierten Katalog droppen: Taste `d` (Kommando:
  [`add-project` in der CLI-Referenz](../reference/cli.md)).
- Exporter-Plugins verwalten: Taste `x` bzw. `exporters` (Kommando).
- Transformationen ansehen/ausführen: Taste `t` bzw. `transforms`,
  `transform-run`, `transform-eval` — Hintergrund:
  [Architektur](../explanation/architecture.md).

> **Sicher probieren ohne Instanz:** `rdmo-questionary-tui --dry-run …` zeigt
> an, was passieren würde, ohne es auszuführen (`tui --dry-run` nutzt eine
> Fake-Verbindung).
