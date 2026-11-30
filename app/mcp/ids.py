"""Opaque record ids for agents.

Database ids are sequential, so an agent that saw two of them could tell how many
records were created in between. MCP shows "<prefix>_<base64url>" instead, where the
second part is deterministic authenticated encryption (AES-SIV) of "<category>:<id>"
under a key derived for the token. An id is stable for one token, differs between
tokens, reveals no order or count, and a forged or foreign one fails to decrypt.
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

PREFIXES = {"patient": "pat"}

# Long enough for any real id; anything longer is rejected before decrypting
_MAX_ENCODED_LENGTH = 64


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


def encode_id(token_id: int, category: str, record_id: int) -> str:
    """The opaque id the token's agent sees for a record."""
    sealed = _cipher_for(token_id).encrypt(f"{category}:{record_id}".encode(), None)
    return (
        f"{PREFIXES[category]}_{base64.urlsafe_b64encode(sealed).rstrip(b'=').decode()}"
    )


def decode_id(token_id: int, category: str, opaque: str) -> Optional[int]:
    """The database id behind an opaque id, or None if it is not a valid one for this token."""
    prefix, _, encoded = (
        opaque.partition("_") if isinstance(opaque, str) else ("", "", "")
    )
    if (
        prefix != PREFIXES[category]
        or not encoded
        or len(encoded) > _MAX_ENCODED_LENGTH
    ):
        return None
    try:
        sealed = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        plain = _cipher_for(token_id).decrypt(sealed, None).decode()
    except (binascii.Error, ValueError, InvalidTag, UnicodeDecodeError):
        return None
    decoded_category, _, record_id = plain.partition(":")
    if decoded_category != category or not record_id.isdigit():
        return None
    return int(record_id)
