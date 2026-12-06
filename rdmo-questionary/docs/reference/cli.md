# CLI-Referenz — `rdmo-questionary`

Alle Befehle im Überblick. Globale Optionen vor dem Subkommando angeben:

```sh
rdmo-questionary [globale Optionen] <befehl> [argumente]
```

## Globale Optionen

| Option | Wirkung |
|---|---|
| `--version` | Paketversion ausgeben |
| `--rdmo-app <pfad>` | Pfad zur RDMO-Instanz (Default: automatische Erkennung, siehe `EDO_RDMO_APP`) |
| `--dry-run` | Nur anzeigen/evaluieren, nicht ausführen (Fake-Verbindung; nie schreibend) |

## Befehle

### list
Varianten mit Installationsstatus anzeigen. Benötigt die Instanz-Umgebung
(liest den Zustand, ändert nichts).

### add &lt;variant&gt;…
Eine oder mehrere Varianten in RDMO importieren — in fester Reihenfolge
`attributes → options → sections → catalog`. Varianten-Schlüssel: `oep`,
`kit`, `dublin-core`.

### remove &lt;variant&gt;…
Variante(n) aus RDMO entfernen — **variante-genau** (löscht nur die Artefakte
dieser Variante).

### preview [variant]
Struktur aus den XML-Quellen rendern (Katalog → Sektionen → Seiten → Fragen →
Attribute/Optionen). Ohne Argument: alle Varianten. Read-only, keine
RDMO-Instanz nötig.

### add-project [doi]
DOI in einen installierten Katalog „droppen“: DataCite-Metadaten holen,
**Feasibility-Prüfung** (ist der Drop-in für diesen Katalog machbar?) und bei
Grünlicht Projekterstellung.

| Option | Wirkung |
|---|---|
| `doi` | der DOI (Default: der Projekt-Standard-DOI) |
| `--catalog <key>` | Ziel-Katalog (Default: erster installierter; mit `--dry-run` erforderlich) |
| `--doi-json <pfad>` | gecachtes DataCite-JSON (Offline-Modus) |
| `--owner <name>` | Projekt-Eigentümer (Default: `admin`) |
| `--force` | Projekt auch bei bereits vorhandenem Titel anlegen |
| `--xml-out <pfad>` | Ablageort des Projekt-XML-Exports (Default: `infrastructure/fixtures/rdmo/doi-<doi>.<variant>.project.xml`) |

Mit `--dry-run` wird **nur** die Feasibility evaluiert, niemals ein Projekt erzeugt.

### transforms [-r root]…
Linkml-map-Transformations-Specs auflisten, die die Registry im deklarierten
Wurzelverzeichnis findet. Read-only, **keine RDMO-Instanz nötig**.

- `-r/--root <ordner>` — zusätzliches Scan-Wurzelverzeichnis (wiederholbar;
  Default: `schema/transformations` plus `EDO_TRANSFORMATIONS_ROOTS`).
- Defekte Specs erscheinen laut als `ERROR`-Zeilen (Datei + Grund) — niemals still.

### transform-run &lt;spec&gt; --source &lt;answers.json&gt;
Einen Spec **ausführen** — mit expliziter Engine-Wahl und Parametern.
Läuft nur im äußeren Environment (linkml-map), keine RDMO-Instanz nötig.

| Option | Wirkung |
|---|---|
| `spec` | Spec-Dateipfad **oder** Registry-Schlüssel (siehe `transforms`) |
| `--source` | Answers-JSON-Dump (Format `{answers: [...]}`) |
| `--engine auto\|bespoke\|linkml-map` | Engine-Wahl (Default `auto`: Spec-Typ wird erkannt; Mismatch schlägt laut fehl) |
| `--sections a,b,…` | Sektions-Teilmenge (Default: alle produzierbaren) |
| `--no-currency-cv` | ISO-4217-CV-Filter der Treibers weglassen (Evaluierungssignal) |
| `-r/--root` | Registry-Wurzel für Schlüssel-Auflösung (nur bei Registry-Schlüssel) |

### transform-eval &lt;spec&gt;… --source &lt;answers.json&gt;
Headless-Evaluierungsharness: **Paritätsmatrix + Timings** über Engines und
Parametrisierungen. Bei einem einzelnen linkml-map-Spec wird die gebündelte
bespoke Zuordnung als Baseline hinzugenommen.

| Option | Wirkung |
|---|---|
| `--repeats <n>` | Timing-Wiederholungen pro Fall (Default 3; min/mean wird gemeldet) |
| `--source-label <text>` | Bezeichnung der Quelle im Report (Default `seed`) |
| `--json` | maschinenlesbarer JSON-Report statt der Human-Tabelle |
| übrige Optionen | wie `transform-run` |

### seed-project [--xml pfad] [--title text] [--owner name]
Stellt sicher, dass das gemeinsame Seed-Projekt existiert (idempotent, über
den Titel lokalisiert); der `--owner` erhält die Owner-Membership.

### exporters &lt;list|install|remove&gt; [key]
Die automatisch erkannten `*-exporter`-Plugins verwalten (derzeit
`madmp-exporter`). `install`/`remove` benötigen den Schlüssel, z. B.:

```sh
rdmo-questionary exporters list
rdmo-questionary exporters install madmp-exporter
rdmo-questionary exporters remove madmp-exporter
```

Beide Aktionen sind idempotent und leiten den Zustand aus den
Konfigurationsdateien (`config/settings/local.py`, `config/urls.py`) ab — nie
aus der laufenden Instanz. **Ein laufender RDMO-Server braucht danach einen
Reload/Neustart.**

### tui
Die interaktive [Textual](https://textual.textualize.io/)-Oberfläche starten
(Tastenbelegung: siehe Tutorial, Schritt 2). Mit `--dry-run` gegen eine
Fake-Verbindung.

### domain convert [input] [-o ausgabe] [--id id] [--name name]
Einen RDMO-Attributes-XML-Export in das LinkML-Schema der **standard
RDMO-Domain** (Pivot-Schicht, `schema/domains/rdmo/`) überführen.
Keine RDMO-Instanz nötig.

| Option | Wirkung |
|---|---|
| `input` | Attributes-XML-Export (Default: `schema/domains/rdmo/attributes.xml`) |
| `-o/--output <pfad>` | Ausgabepfad (Default: `rdmo.linkml.yaml` neben dem Input) |
| `--id <uri>` | Schema-ID (Default: `https://w3id.org/edo/domains/rdmo`) |
| `--name <name>` | Schema-Name (Default: `rdmo-schema`) |

Attribute mit Kindern werden Klassen; Blatt-Attribute werden **generische
Top-Level-Slots**, die von allen Klassen mit demselben Schlüssel geteilt
werden (siehe `rdmo_questionary/rdmo_attributes_to_linkml.py` und die
Projekt-README).

### domain tui [input] [-o ausgabe]
Interaktiver Attributbaum-Browser (Textual): Baum links, generiertes
Schema rechts, `o` öffnen, `s` speichern, `q` beenden.

## Umgebungsvariablen

| Variable | Wirkung |
|---|---|
| `EDO_RDMO_APP` | Override für die automatisch erkannte RDMO-Instanz |
| `EDO_TRANSFORMATIONS_ROOTS` | zusätzliche Registry-Wurzeln (`os.pathsep`-getrennt) |
| `EDO_SCHEMA_DIRS` | zusätzliche Ordner für die Schema-Erkennung im Generate-Dialog (`os.pathsep`-getrennt) |
