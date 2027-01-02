"""Opaque record ids for agents.

Database ids are sequential, so an agent that saw two of them could tell how many
records were created in between. MCP shows "<prefix>_<base64url>" instead, where the
second part is deterministic authenticated encryption (AES-SIV) of "<category>:" and
the id in a fixed number of bytes, under a key derived for the token. An id is stable
for one token, differs between tokens, reveals no order or count (all ids of a kind
are the same length), and a forged or foreign one fails to decrypt. Only the exact
string that was issued is accepted.

A pagination cursor is sealed the same way, so it is as opaque and cannot be edited.
"""

import base64
import binascii
from functools import lru_cache
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESSIV
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

# One prefix per kind of record an agent can address; app.mcp.registry checks that
# every kind it defines has exactly one.
PREFIXES = {
    "patient": "pat",
    "allergies": "alg",
    "conditions": "cnd",
    "medications": "med",
    "lab_results": "lab",
    "lab_components": "cmp",
    "immunizations": "imm",
    "procedures": "prc",
    "injuries": "inj",
    "symptoms": "sym",
    "symptom_occurrences": "occ",
    "vitals": "vit",
    "visits": "visit",
    "treatments": "trt",
    "medical_equipment": "eqp",
    "insurance": "ins",
    "emergency_contacts": "ecn",
    "family_history": "fam",
    "family_conditions": "fcnd",
    "imaging_studies": "img",
    "blood_donations": "don",
    "documents": "file",
    "practitioners": "prac",
    "pharmacies": "pharm",
    "practices": "org",
}
CURSOR_PREFIX = "cur"

# Long enough for any real id; anything longer is rejected before decrypting
_MAX_ENCODED_LENGTH = 64
# Every database id fits, so an id's length does not follow the number
_RECORD_ID_BYTES = 8


@lru_cache(maxsize=256)
def _cipher(token_id: int, secret_key: str, salt: str) -> AESSIV:
    key = HKDF(
        algorithm=hashes.SHA256(),
        length=64,
        salt=salt.encode(),
        info=f"medikeep-mcp-ids:token:{token_id}".encode(),
    ).derive(secret_key.encode())
    return AESSIV(key)


def _cipher_for(token_id: int) -> AESSIV:
    return _cipher(token_id, settings.SECRET_KEY, settings.MCP_IDS_SALT)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _seal(token_id: int, prefix: str, plain: bytes) -> str:
    return f"{prefix}_{_base64url(_cipher_for(token_id).encrypt(plain, None))}"


def _unseal(token_id: int, prefix: str, opaque: str) -> Optional[bytes]:
    """What was sealed in opaque, or None unless it is exactly a string we issued."""
    found, _, encoded = (
        opaque.partition("_") if isinstance(opaque, str) else ("", "", "")
    )
    if found != prefix or not encoded or len(encoded) > _MAX_ENCODED_LENGTH:
        return None
    try:
        sealed = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        # The decoder skips characters outside the alphabet and spare trailing
        # bits, so other strings give the same bytes
        if _base64url(sealed) != encoded:
            return None
        return _cipher_for(token_id).decrypt(sealed, None)
    except (binascii.Error, ValueError, InvalidTag):
        return None


def encode_id(token_id: int, category: str, record_id: int) -> str:
    """The opaque id the token's agent sees for a record."""
    plain = f"{category}:".encode() + record_id.to_bytes(_RECORD_ID_BYTES, "big")
    return _seal(token_id, PREFIXES[category], plain)


def decode_id(token_id: int, category: str, opaque: str) -> Optional[int]:
    """The database id behind an opaque id, or None if it is not a valid one for this token."""
    plain = _unseal(token_id, PREFIXES[category], opaque)
    label = f"{category}:".encode()
    if plain is None or not plain.startswith(label):
        return None
    record_id = plain[len(label) :]
    if len(record_id) != _RECORD_ID_BYTES:
        return None
    return int.from_bytes(record_id, "big")


def encode_cursor(token_id: int, fingerprint: str, offset: int) -> str:
    """An opaque cursor to the page starting at offset, for one query (its fingerprint)."""
    return _seal(token_id, CURSOR_PREFIX, f"cursor:{fingerprint}:{offset}".encode())


def decode_cursor(token_id: int, opaque: str) -> Optional[tuple[str, int]]:
    """The (fingerprint, offset) in a cursor, or None if it is not a valid one for this token."""
    plain = _unseal(token_id, CURSOR_PREFIX, opaque)
    if plain is None:
        return None
    label, _, rest = plain.decode(errors="replace").partition(":")
    fingerprint, _, offset = rest.partition(":")
    if label != "cursor" or not fingerprint or not offset.isdigit():
        return None
    return fingerprint, int(offset)
