"""Entity file names may include Unicode and colons used in clinic dates."""

import pytest
from pydantic import ValidationError

from app.schemas.entity_file import EntityFileCreate


def _create(file_name: str) -> EntityFileCreate:
    return EntityFileCreate(
        entity_type="procedure",
        entity_id=1,
        file_name=file_name,
        file_path="papra://",
        file_type="application/pdf",
        file_size=12,
        storage_backend="papra",
    )


def test_colon_and_georgian_filename_is_accepted():
    name = "ავერსი - ეზოფაგოგასტროდუოდენოსკოპია - 09:09:2026.pdf"
    assert _create(name).file_name == name


@pytest.mark.parametrize("file_name", ["../secret.pdf", "folder/file.pdf", "a\\b.pdf"])
def test_path_separators_are_rejected(file_name):
    with pytest.raises(ValidationError, match="invalid characters"):
        _create(file_name)
