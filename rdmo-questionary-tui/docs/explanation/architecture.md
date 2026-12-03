# Architektur — wie rdmo-questionary-tui aufgebaut ist und warum

Dieses Dokument erklärt die **Entscheidungen** hinter dem Paket: die
Zwei-Umgebungs-Brücke, die Registry-Konvention, das Prinzip der lauten Fehler
und die Zwei-Engine-Welt der Transformationen.

## Das Grundproblem: zwei getrennte Python-Welten

RDMO ist Django. Die RDMO-Modelle (`rdmo.projects.*`, Questionnaires,
Options …) existieren **nur** im Environment der RDMO-Instanz
(`infrastructure/Servers/rdmo-app/env`). Das TUI-Paket lebt bewusst **außerhalb**
dieser Umgebung — im „äußeren“ Environment des Repos. Direkte ORM-Imports
wären dort unmöglich (oder würden die Abhängigkeitswelt des Pakets sprengen).

Die Lösung ist eine **Zwei-Phasen-Brücke** (`rdmo_bridge.py`):

```
┌─ äußeres Environment ─────────────────────────────┐
│ CLI / TUI                                          │
│   entscheidet WAS und baut ein stdlib-only-Script │
└──────────────────────┬─────────────────────────────┘
                       │ RdmoConnection.run_python(script)
                       ▼
┌─ RDMO-Instanz-Environment ────────────────────────┐
│ rdmo_app/env/bin/python                            │
│   DJANGO_SETTINGS_MODULE=config.settings           │
│   django.setup() → ORM-Operation → Ergebnis auf    │
│   stdout (strukturiert)                            │
└────────────────────────────────────────────────────┘
```

Die genauen Kind-Prozess-Payloads liegen in `orm_ops.py`. Zwei Konsequenzen:

1. **Testbarkeit durch Injektion:** `FakeRdmoConnection` ersetzt die Verbindung
   pro Aufruf — die gesamte Logik ist ohne laufendes RDMO unit-testbar.
2. **Ein Instanzort, viele Werkzeuge:** die Instanz wird aus dem Repo-Layout
   aufgelöst (`EDO_RDMO_APP` → `infrastructure/Servers/rdmo-app` → …) und ist
   per `--rdmo-app` übersteuerbar. Dasselbe Muster nutzt `edo_infra`.

## Fragebogen-Varianten: Selbstständige Ordner, feste Reihenfolge

Jede Variante (`oep`, `kit`, `dublin-core`) lebt in einem eigenen Ordner unter
`components/socket-rdmo/pigeon-questionary/<key>/` mit einheitlicher Struktur:
`schema/` (das Metadaten-Schema, für das der Fragebogen entwickelt wurde),
`xml/` (die importierbaren Artefakte) und `rdmo_mapping.md` (die Abbildung auf
die RDMO-Domain). „Pigeon“ ist interner Projekt-Codename — die Nutzer sehen
nur die Labels (OEP Catalog, KIT Publication Catalog, Dublin-Core Catalog).

Der Import folgt der festen Reihenfolge `attributes → options → sections →
catalog`, weil RDMO Referenzen beim Import auflöst. Das Entfernen ist
**variante-genau**: Es löscht genau die Artefakte der Variante — niemals fremde
Daten. Beides zusammen macht die Varianten austauschbar und die Operationen
idempotent.

## Exporter-Plugins: Konvention statt Konfiguration

Jeder `*-exporter`-Ordner unter `components/socket-rdmo/` (Src-Layout mit
`pyproject.toml`) wird automatisch erkannt. Wie sich ein Exporter in RDMO
registriert, deklariert er **selbst** in seiner `pyproject.toml`
(`[tool.edo-exporter]`: `plugin_key`, `label`, `plugin_class`, `url_prefix`).
Der TUI/CLI-Code kennt keine Exporter im Detail — er führt nur die deklarierten
Schritte aus (editable Install in die Instanz-Umgebung, markierte Blöcke in
`config/settings/local.py` und `config/urls.py`, Verifikation in der Instanz).
Der Installationszustand wird aus den **Konfigurationsdateien** abgeleitet,
nie aus der laufenden Instanz — so bleibt `install`/`remove` idempotent.

## Transformationen: Registry-Konvention statt Registry-Datenbank

Seit FEAT-015 gilt das EDO-Paradigma: Jede Transformation ist **vollständig
durch eine linkml-map-Spezifikation beschrieben**; die ausführenden Engines
sind generische Treiber. Eine neue Transformation „installiert“ man, indem man
einen Ordner in die kanonische Baumstruktur legt — ohne Codeänderung:

```
schema/transformations/
  <source>__to__<target>/
    map.linkml-map.yaml     # DIE Spezifikation — gesamte Mapping-Logik
    README.md               # Provenienz: Karten, Engine, Verifikation
```

Die Registry (`transform_registry.py`) erkennt Specs **per Konvention**:
Gültige Specs werden zu `TransformSpec`-Datensätzen; alles, was wie ein Spec
aussieht, aber nicht validiert, wird **laut** als `SpecError` gemeldet
(Datei + Grund). Nichts wird still übersprungen.

### Zwei Engines, eine Spezifikation

Es gibt zwei Ausführungsmotoren für vergleichbare Aufgaben:

- **bespoke** — der maDMP-Renderer (`renderer.py` + `madmp-export.mapping.yaml`,
  siehe `madmp-exporter`): eine kleine Blatt-Grammatik, Domain-Wissen in YAML.
- **linkml-map** — der deklarative Weg (`transformation_linkml.py`): die Spec
  *ist* ein linkml-map-Dokument, der Treiber ist generisch.

`transform-run` wählt die Engine explizit (`--engine auto|bespoke|linkml-map`;
`auto` erkennt den Spec-Typ und scheitert laut bei Mismatch),
`transform-eval` vergleicht beide **parametrisiert** (Paritätsmatrix +
Timings). Ziel ist eine evidenzbasierte Entscheidung, welche Engine welchen
Sektionsträger trägt — und, ab FEAT-018, die Verpackung jedes
„Round Trips“ in ein reproduzierbares RO-Crate.

### Generate + Edit im TUI (CF2-013-T02)

Der Transforms-Bildschirm (`t`) listet die Registry; `g` scaffoldet einen
Entwurf aus einem Schema-Paar (`transform_scaffold.py` — Starter-Derivation,
Provenienz-README, niemals Überschreiben); `e` öffnet einen Editor, der beim
Speichern **vor dem Schreiben validiert**: Ein ungültiger Spec landet nie auf
der Platte — der Inhalt wird bei fehlgeschlagener Validierung restauriert und
der Grund laut gemeldet.

## Das durchgängige Prinzip: laute Fehler

Fehler werden niemals still geschluckt: nicht existierende Registry-Wurzeln,
kaputte Specs, gescheiterte Scaffoldings, abgelehnte Speicherungen — alles
erscheint mit Datei + Grund direkt in der Oberfläche. Das ist bewusst
gegenteilig zu „best effort still“-Skripten und die Voraussetzung dafür, dass
Kuratierende den Zustand jederzeit verstehen.

## Teststrategie

- **Unit/Mock-Tests** (`pytest -m "not live"`): über 230 Tests, komplett ohne
  RDMO — dank `FakeRdmoConnection` und headless Textual-Tests (`run_test`).
- **Live-Smoke** (optional, read-only): läuft im Instanz-Environment, prüft nur
  den Installationsstatus.
- Harnesses unter `schema/transformations/answers__to__madmp/` verifizieren
  Engine-Parität auf dem gemeinsamen Seed-Projekt.
