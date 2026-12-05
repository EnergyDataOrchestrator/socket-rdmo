"""socket-rdmo wiring through the regimo_core Socket framework (WP2).

The socket is declared once here — identity, ingest and emit maps — instead
of being hand-rolled at every call site. The round-trip crate records the
declaration as socket provenance (``execute_roundtrip`` → ``recipe.json``),
so a crate says not only *which transformation* ran but *which socket*
performed it and on which topic the result is emitted.

The declaration is introspection-only today: the crate round trip is
file-based (no bus). Publishing the produced document on ``edo.dmp.v1``
through :meth:`regimo_core.socket.Socket.publish` is the natural next wiring
step once the TUI gains an emit screen.
"""

from __future__ import annotations

from regimo_core.notifications import notification_registry
from regimo_core.registry import SocketSpec
from regimo_core.socket import Socket

#: topic carrying the maDMP first payload (CF1-001) — resolved from the
#: notification registry (the SSOT for *what* is being moved), not hardcoded.
DMP_TOPIC = notification_registry().kind("dmp").topic


def roundtrip_socket() -> Socket:
    """The socket-rdmo declaration for the answers → maDMP round trip."""
    return (
        Socket(
            SocketSpec(
                socket_id="socket-rdmo",
                name="socket-rdmo",
                description=(
                    "RDMO socket: ingest answers, emit the maDMP payload "
                    "(CF1-001 first payload round trip)."
                ),
            )
        )
        .emits(DMP_TOPIC, spec_ref="madmp-exporter")
    )


def roundtrip_declaration() -> dict:
    """JSON-serialisable socket provenance for the round-trip crate record."""
    return roundtrip_socket().declaration()
