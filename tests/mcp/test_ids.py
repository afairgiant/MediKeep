"""Opaque record ids: stable per token, different across tokens, unforgeable."""

import pytest

from app.mcp.ids import PREFIXES, decode_cursor, decode_id, encode_cursor, encode_id
from app.mcp.record_args import MAX_ID_LENGTH
from app.mcp.registry import KINDS

_BASE64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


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


def test_every_kind_has_its_own_prefix_and_ids_do_not_cross_kinds():
    ids = {kind: encode_id(3, kind, 5) for kind in KINDS}

    assert len({opaque.partition("_")[0] for opaque in ids.values()}) == len(KINDS)
    for kind, opaque in ids.items():
        assert decode_id(3, kind, opaque) == 5
        assert all(
            decode_id(3, other, opaque) is None for other in KINDS if other != kind
        )


def test_a_cursor_round_trips_for_its_token_only():
    cursor = encode_cursor(4, "abc123def456", 40)

    assert cursor.startswith("cur_")
    assert decode_cursor(4, cursor) == ("abc123def456", 40)
    assert decode_cursor(5, cursor) is None


@pytest.mark.parametrize(
    "cursor",
    ["cur_", "cur_AAAA", "cur_" + "A" * 200, "nonsense", "", None, 7, "pat_abc"],
)
def test_forged_or_malformed_cursors_are_refused(cursor):
    assert decode_cursor(4, cursor) is None


def test_an_id_is_not_a_cursor_and_a_cursor_is_not_an_id():
    assert decode_cursor(4, encode_id(4, "patient", 9)) is None
    assert decode_id(4, "patient", encode_cursor(4, "abc123def456", 9)) is None


@pytest.mark.parametrize("kind", PREFIXES)
def test_an_ids_length_says_nothing_about_the_database_id(kind):
    largest = 2**63 - 1
    small, large = encode_id(3, kind, 1), encode_id(3, kind, largest)

    assert len(small) == len(large) <= MAX_ID_LENGTH
    assert decode_id(3, kind, small) == 1
    assert decode_id(3, kind, large) == largest


def _respellings(opaque):
    """Other strings that a lenient base64 decoder reads as the same bytes."""
    prefix, _, body = opaque.partition("_")
    spare_bit = _BASE64URL[_BASE64URL.index(body[-1]) ^ 1]
    assert "-" in body or "_" in body
    return [
        f"{prefix}_{body[:4]}!!!!{body[4:]}",
        f"{prefix}_{body[:-1]}{spare_bit}",
        f"{opaque}====",
        f"{prefix}_{body.replace('-', '+').replace('_', '/')}",
    ]


def test_only_the_issued_spelling_of_an_id_is_accepted():
    opaque = next(
        o for o in (encode_id(7, "patient", n) for n in range(1, 200)) if "-" in o[4:]
    )

    for other in _respellings(opaque):
        assert decode_id(7, "patient", other) is None, other


def test_only_the_issued_spelling_of_a_cursor_is_accepted():
    cursor = next(
        c
        for c in (encode_cursor(4, "abc123def456", n) for n in range(1, 200))
        if "-" in c[4:]
    )

    for other in _respellings(cursor):
        assert decode_cursor(4, other) is None, other
