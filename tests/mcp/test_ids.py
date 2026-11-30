"""Opaque record ids: stable per token, different across tokens, unforgeable."""

import pytest

from app.mcp.ids import decode_id, encode_id


def test_ids_are_stable_within_a_token_and_differ_between_tokens():
    first = encode_id(1, "patient", 42)
    assert first == encode_id(1, "patient", 42)
    assert first != encode_id(2, "patient", 42)
    assert first.startswith("pat_")
    assert "42" not in first.removeprefix("pat_")


def test_an_id_decodes_only_for_its_own_token():
    opaque = encode_id(7, "patient", 99)
    assert decode_id(7, "patient", opaque) == 99
    assert decode_id(8, "patient", opaque) is None


@pytest.mark.parametrize(
    "opaque",
    [
        "pat_",
        "pat_AAAA",
        "pat_" + "A" * 200,
        "pat_not*base64",
        "xyz_" + encode_id(7, "patient", 99).removeprefix("pat_"),
        "99",
        "",
        None,
        12,
    ],
)
def test_forged_or_malformed_ids_are_refused(opaque):
    assert decode_id(7, "patient", opaque) is None


def test_a_tampered_id_is_refused():
    opaque = encode_id(7, "patient", 99)
    flipped = opaque[:-1] + ("A" if opaque[-1] != "A" else "B")
    assert decode_id(7, "patient", flipped) is None
