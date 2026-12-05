"""Read a stored DICOM file's header as a tree of tags for the viewer's tag panel."""

from pathlib import Path
from typing import Any, Dict, List

import pydicom
from pydicom.datadict import dictionary_description, dictionary_VR, keyword_for_tag
from pydicom.dataelem import RawDataElement
from pydicom.dataset import Dataset
from pydicom.multival import MultiValue
from pydicom.tag import BaseTag

MAX_VALUE_LENGTH = 1024
MAX_SEQUENCE_ITEMS = 50
MAX_TAGS = 5000
_BINARY_VRS = {"OB", "OD", "OF", "OL", "OV", "OW", "UN"}
_ELLIPSIS = "…"


class _Budget:
    """Tags left to return; once spent, the rest of the file is left out."""

    def __init__(self, tags: int):
        self.left = tags
        self.truncated = False

    def take(self) -> bool:
        if self.left <= 0:
            self.truncated = True
            return False
        self.left -= 1
        return True


def read_dicom_tags(path: Path) -> Dict[str, Any]:
    """Every header tag of the file, file meta first, as {"tags": [...], "truncated": bool}.

    Binary values are reported by length only and are not read. Raises pydicom or
    OS errors for a file that cannot be parsed.
    """
    # Larger values stay on disk until asked for, so binary ones are never read
    ds = pydicom.dcmread(path, stop_before_pixels=True, defer_size=MAX_VALUE_LENGTH)
    budget = _Budget(MAX_TAGS)
    tags = []
    file_meta = getattr(ds, "file_meta", None)
    if file_meta is not None:
        tags.extend(_dataset_tags(file_meta, budget))
    tags.extend(_dataset_tags(ds, budget))
    return {"tags": tags, "truncated": budget.truncated}


def _dataset_tags(ds: Dataset, budget: _Budget) -> List[Dict[str, Any]]:
    tags = []
    for tag in ds.keys():
        if not budget.take():
            break
        tags.append(_tag(ds, tag, budget))
    return tags


def _tag(ds: Dataset, tag: BaseTag, budget: _Budget) -> Dict[str, Any]:
    raw = ds.get_item(tag, keep_deferred=True)
    vr = _vr(raw, tag)
    node: Dict[str, Any] = {
        "tag": f"{tag.group:04X},{tag.element:04X}",
        "keyword": keyword_for_tag(tag) if not tag.is_private else "",
        "name": _name(tag),
        "vr": vr,
        "value": None,
        "binary_length": None,
        "items": None,
    }
    if _is_binary(vr):
        node["binary_length"] = _length(raw)
    elif vr == "SQ":
        items = ds[tag].value
        if len(items) > MAX_SEQUENCE_ITEMS:
            budget.truncated = True
        node["items"] = [
            _dataset_tags(item, budget) for item in items[:MAX_SEQUENCE_ITEMS]
        ]
    else:
        elem = ds[tag]
        # Reading settles a dictionary VR such as "US or SS" from the rest of the file
        if " or " in vr:
            node["vr"] = str(elem.VR)
        node["value"] = _text(elem.value)
    return node


def _is_binary(vr: str) -> bool:
    """True for a binary VR, or a dictionary VR such as "OB or OW" that may be one."""
    return any(part in _BINARY_VRS for part in vr.split(" or "))


def _vr(raw: Any, tag: BaseTag) -> str:
    """The stored VR, else the dictionary's, which may name several (e.g. "US or SS")."""
    if raw.VR:
        return str(raw.VR)
    if tag.is_private_creator:
        return "LO"
    try:
        return dictionary_VR(tag)
    except KeyError:
        return "UN"


def _name(tag: BaseTag) -> str:
    """Standard name, or empty for a private or unknown tag."""
    if tag.is_private:
        return ""
    try:
        return dictionary_description(tag)
    except KeyError:
        return ""


def _length(raw: Any) -> int:
    if isinstance(raw, RawDataElement):
        return raw.length
    value = raw.value
    return len(value) if value is not None else 0


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (MultiValue, list, tuple)):
        text = "\\".join(str(item) for item in value)
    elif isinstance(value, bytes):
        text = value.decode("latin-1")
    else:
        text = str(value)
    text = text.replace("\x00", "").strip()
    if len(text) > MAX_VALUE_LENGTH:
        return text[:MAX_VALUE_LENGTH] + _ELLIPSIS
    return text
