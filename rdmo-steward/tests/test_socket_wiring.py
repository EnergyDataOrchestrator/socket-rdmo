"""Tests for socket-rdmo transformation method selection (REF-011 Wave 2).

The default method derives from ``schema/transformations/rdmo__to__madmp/``;
that map is still *to be authored*, so the default is loud until it exists.
Explicit ``method="bespoke"`` keeps the legacy ``madmp-exporter`` declaration.
"""

from __future__ import annotations

import pytest

from regimo_core.socket import SocketError

from rdmo_steward.socket_wiring import (
    LEGACY_EXPORTER_SPEC_REF,
    RDMO_TRANSFORMATION,
    roundtrip_declaration,
    roundtrip_socket,
)


def test_default_method_is_loud_until_rdmo_transformation_is_authored() -> None:
    with pytest.raises(SocketError,
                       match=f"{RDMO_TRANSFORMATION}.*to be authored"):
        roundtrip_socket()


def test_explicit_linkml_map_is_loud_until_map_is_authored() -> None:
    with pytest.raises(SocketError, match="to be authored"):
        roundtrip_socket("linkml-map")


def test_explicit_bespoke_keeps_legacy_exporter_declaration() -> None:
    snapshot = roundtrip_declaration("bespoke")
    emit = snapshot["emit"][0]
    assert emit["spec_ref"] == LEGACY_EXPORTER_SPEC_REF
    assert emit["impl_kind"] == "linkml-map"


def test_unknown_method_is_loud() -> None:
    with pytest.raises(SocketError, match="unknown RDMO resolution method"):
        roundtrip_socket("regex-magic")
