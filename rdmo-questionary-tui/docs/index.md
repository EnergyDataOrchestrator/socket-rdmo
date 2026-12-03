# rdmo-questionary-tui — Dokumentation

Dieses Paket ist das Werkzeug der Daten-Kuratierung im EDO-Projekt: ein
[Textual](https://textual.textualize.io/)-Terminal-UI **und** eine CLI zum
Verwalten der EDO-Fragebogen-Varianten (OEP, KIT, Dublin-Core) sowie der
`*-exporter`-Plugins auf einer laufenden RDMO-Instanz.

Die Dokumentation folgt dem [Diátaxis-Framework](https://diataxis.de/) —
vier Dokumenttypen für vier Lesabsichten:

| Ich will … | Dokument | Typ |
|---|---|---|
| das Werkzeug von Grund auf **lernen** | [Erste Schritte (Tutorial)](tutorials/getting-started.md) | Tutorial |
| ein **bestimmtes Problem lösen** (Fragebogen/Exporter/Projekt/Transformation) | How-to-Guides *(folgen — noch nicht geschrieben)* | How-to |
| **nachschlagen** — Befehle, Flags, Tasten | [CLI-Referenz](reference/cli.md) | Referenz |
| **verstehen**, wie das Paket aufgebaut ist und warum | [Architektur](explanation/architecture.md) | Erklärung |

## Schnellstart

```sh
# aus dem Repo-Wurzelverzeichnis, im äußeren Environment:
rdmo-questionary-tui tui          # interaktive TUI
rdmo-questionary-tui --help       # alle Befehle
rdmo-questionary-tui list         # Varianten + Installationsstatus
```

## Aktueller Stand dieser Dokumentation

**Starter-Set** (dieser Stand): Index · Tutorial „Erste Schritte“ ·
CLI-Referenz · Architektur-Erklärung.

**Geplant:** How-to-Guides (Fragebogen verwalten, Exporter installieren,
Transformationen ausführen/evaluieren, Projekte per DOI anlegen) und eine
TUI-Referenz (Bildschirme, Tastenbelegungen).
