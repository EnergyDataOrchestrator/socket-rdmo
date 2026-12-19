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

Transformation method (EDO rule: all transformation knowledge lives under
``schema/transformations``): the default is derived from the registered
``rdmo__to__madmp`` transformation folder via
:func:`regimo_core.socket.resolve_method`. That map is still *to be authored*
(``schema/transformations/rdmo__to__madmp/README.md``), so the default raises
loudly until it exists; ``method="bespoke"`` keeps the legacy
``madmp-exporter`` declaration explicitly selectable.
"""

from __future__ import annotations

from typing import Optional

from regimo_core.notifications import notification_registry
from regimo_core.registry import SocketSpec
from regimo_core.socket import (
    MapRunError,
    Socket,
    SocketError,
    resolve_method,
)

#: topic carrying the maDMP first payload (CF1-001) — resolved from the
#: notification registry (the SSOT for *what* is being moved), not hardcoded.
DMP_TOPIC = notification_registry().kind("dmp").topic

#: registered transformation folder for the RDMO → maDMP link
#: (``schema/transformations/rdmo__to__madmp/``, status: to be authored).
RDMO_TRANSFORMATION = "rdmo__to__madmp"

#: legacy declarative exporter (``components/socket-rdmo/madmp-exporter/``)
#: kept as the explicit bespoke opt-in.
LEGACY_EXPORTER_SPEC_REF = "madmp-exporter"

#: methods selectable for socket-rdmo (bespoke legacy exporter, or the
#: schema-declared transformation kinds).
RDMO_METHODS = ("bespoke", "linkml-map", "java-class")


def roundtrip_socket(method: Optional[str] = None) -> Socket:
    """The socket-rdmo declaration for the answers → maDMP round trip.

    ``method`` defaults to the method derived from
    ``schema/transformations/rdmo__to__madmp/``; explicit ``"bespoke"`` keeps
    the legacy ``madmp-exporter`` declaration.
    """
    if method is not None and method not in RDMO_METHODS:
        raise SocketError(
            f"unknown RDMO resolution method {method!r} — expected one of "
            f"{', '.join(RDMO_METHODS)}")
    if method == "bespoke":
        emit_ref = LEGACY_EXPORTER_SPEC_REF
        emit_kind = "linkml-map"
    else:
        try:
            resolved = resolve_method(RDMO_TRANSFORMATION, method,
                                      allowed=RDMO_METHODS)
        except MapRunError as exc:
            raise SocketError(
                "socket-rdmo: cannot derive the transformation method for "
                f"{RDMO_TRANSFORMATION!r} — its linkml-map specification is "
                "'to be authored' "
                "(schema/transformations/rdmo__to__madmp/README.md); pass "
                "method='bespoke' for the legacy madmp-exporter declaration "
                f"({exc})") from exc
        emit_ref = RDMO_TRANSFORMATION
        emit_kind = resolved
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
        .emits(DMP_TOPIC, spec_ref=emit_ref, impl_kind=emit_kind)
    )


def roundtrip_declaration(method: Optional[str] = None) -> dict:
    """JSON-serialisable socket provenance for the round-trip crate record."""
    return roundtrip_socket(method).declaration()
