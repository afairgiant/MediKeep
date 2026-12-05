"""Tests for reading a DICOM file's header tags for the viewer."""

import io

import pytest
from pydicom import filereader
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.errors import InvalidDicomError
from pydicom.sequence import Sequence
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, ImplicitVRLittleEndian

from app.services import imaging_tags
from app.services.imaging_tags import read_dicom_tags
from tests.utils.dicom import dicom_bytes, write


def _file(tmp_path, build=None, transfer_syntax=ExplicitVRLittleEndian):
    """A small file; build(ds) adds elements before it is saved."""
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = CTImageStorage
    meta.MediaStorageSOPInstanceUID = "1.2.3.4"
    meta.TransferSyntaxUID = transfer_syntax
    ds = FileDataset("t.dcm", {}, file_meta=meta, preamble=b"\x00" * 128)
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = "1.2.3.4"
    if build:
        build(ds)
    buffer = io.BytesIO()
    ds.save_as(buffer, enforce_file_format=True)
    return write(tmp_path / "t.dcm", buffer.getvalue())


def _by_keyword(tags):
    return {tag["keyword"]: tag for tag in tags if tag["keyword"]}


def test_lists_file_meta_then_dataset_with_names(tmp_path):
    result = read_dicom_tags(write(tmp_path / "a.dcm", dicom_bytes()))

    tags = result["tags"]
    assert result["truncated"] is False
    groups = [t["tag"][:4] for t in tags]
    first_dataset_tag = next(i for i, g in enumerate(groups) if g != "0002")
    assert first_dataset_tag > 0
    assert "0002" not in groups[first_dataset_tag:]
    name = _by_keyword(tags)["PatientName"]
    assert name == {
        "tag": "0010,0010",
        "keyword": "PatientName",
        "name": "Patient's Name",
        "vr": "PN",
        "value": "User^Test",
        "binary_length": None,
        "items": None,
    }
    assert _by_keyword(tags)["TransferSyntaxUID"]["value"] == ExplicitVRLittleEndian


def test_pixel_data_is_left_out(tmp_path):
    result = read_dicom_tags(write(tmp_path / "a.dcm", dicom_bytes()))

    assert "PixelData" not in _by_keyword(result["tags"])
    assert _by_keyword(result["tags"])["Rows"]["value"] == "2"


def test_binary_values_give_only_their_length_and_are_not_read(tmp_path, monkeypatch):
    def build(ds):
        ds.add_new(0x00091010, "OB", b"\x01" * 4096)

    path = _file(tmp_path, build)

    def no_deferred_read(*_args, **_kwargs):
        raise AssertionError("a binary value was read")

    monkeypatch.setattr(filereader, "read_deferred_data_element", no_deferred_read)

    result = read_dicom_tags(path)

    private = next(t for t in result["tags"] if t["tag"] == "0009,1010")
    assert private["value"] is None
    assert private["binary_length"] == 4096
    assert private["keyword"] == "" and private["name"] == ""


def test_multiple_values_are_joined_and_long_text_is_cut(tmp_path):
    def build(ds):
        ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
        ds.ImageComments = "x" * (imaging_tags.MAX_VALUE_LENGTH + 10)

    tags = _by_keyword(read_dicom_tags(_file(tmp_path, build))["tags"])

    assert tags["ImageType"]["value"] == "ORIGINAL\\PRIMARY\\AXIAL"
    comment = tags["ImageComments"]["value"]
    assert len(comment) == imaging_tags.MAX_VALUE_LENGTH + 1
    assert comment.endswith("…")


def _forbid_full_reads(monkeypatch):
    def no_deferred_read(*_args, **_kwargs):
        raise AssertionError("a whole long value was read")

    monkeypatch.setattr(filereader, "read_deferred_data_element", no_deferred_read)


def test_long_text_is_read_only_as_far_as_shown(tmp_path, monkeypatch):
    def build(ds):
        ds.ImageComments = "ab" * 5000

    path = _file(tmp_path, build)
    _forbid_full_reads(monkeypatch)

    comment = _by_keyword(read_dicom_tags(path)["tags"])["ImageComments"]["value"]

    assert comment == "ab" * (imaging_tags.MAX_VALUE_LENGTH // 2) + "…"


def test_long_number_lists_show_their_first_values(tmp_path, monkeypatch):
    def build(ds):
        ds.add_new(0x00189219, "FD", [float(n) for n in range(1000)])

    path = _file(tmp_path, build)
    _forbid_full_reads(monkeypatch)

    tags = read_dicom_tags(path)["tags"]
    values = next(t for t in tags if t["tag"] == "0018,9219")["value"]

    assert values.startswith("0.0\\1.0\\2.0\\")
    assert values.endswith("127.0…")


def test_long_text_keeps_its_character_set(tmp_path, monkeypatch):
    def build(ds):
        ds.SpecificCharacterSet = "ISO_IR 192"
        ds.ImageComments = "é" * 2000

    path = _file(tmp_path, build)
    _forbid_full_reads(monkeypatch)

    comment = _by_keyword(read_dicom_tags(path)["tags"])["ImageComments"]["value"]

    assert comment.startswith("é" * 100)
    assert comment.endswith("…")


def test_sequences_nest_their_items(tmp_path):
    def build(ds):
        item = Dataset()
        item.CodeValue = "T-D3000"
        item.CodeMeaning = "Chest"
        ds.AnatomicRegionSequence = Sequence([item])

    tags = _by_keyword(read_dicom_tags(_file(tmp_path, build))["tags"])

    sequence = tags["AnatomicRegionSequence"]
    assert sequence["vr"] == "SQ"
    assert sequence["value"] is None
    assert [
        [(t["keyword"], t["value"]) for t in item] for item in sequence["items"]
    ] == [[("CodeValue", "T-D3000"), ("CodeMeaning", "Chest")]]


def test_implicit_vr_files_take_the_vr_from_the_dictionary(tmp_path):
    def build(ds):
        ds.Modality = "MR"

    path = _file(tmp_path, build, transfer_syntax=ImplicitVRLittleEndian)

    tags = _by_keyword(read_dicom_tags(path)["tags"])

    assert tags["Modality"]["vr"] == "CS"
    assert tags["Modality"]["value"] == "MR"


def test_implicit_vr_binary_data_with_a_choice_of_vrs_is_not_read(
    tmp_path, monkeypatch
):
    def build(ds):
        ds.add_new(0x60003000, "OW", b"\x01\x02" * 3000)

    path = _file(tmp_path, build, transfer_syntax=ImplicitVRLittleEndian)

    def no_deferred_read(*_args, **_kwargs):
        raise AssertionError("a binary value was read")

    monkeypatch.setattr(filereader, "read_deferred_data_element", no_deferred_read)

    overlay = _by_keyword(read_dicom_tags(path)["tags"])["OverlayData"]

    assert overlay["vr"] == "OB or OW"
    assert overlay["value"] is None
    assert overlay["binary_length"] == 6000


def test_implicit_vr_choice_of_number_types_is_settled_from_the_file(tmp_path):
    def build(ds):
        ds.PixelRepresentation = 0
        ds.add_new(0x00280106, "US", 5)

    path = _file(tmp_path, build, transfer_syntax=ImplicitVRLittleEndian)

    smallest = _by_keyword(read_dicom_tags(path)["tags"])["SmallestImagePixelValue"]

    assert smallest["vr"] == "US"
    assert smallest["value"] == "5"


def test_implicit_vr_private_creator_shows_its_name(tmp_path):
    def build(ds):
        ds.add_new(0x00090010, "LO", "ACME 1.0")

    path = _file(tmp_path, build, transfer_syntax=ImplicitVRLittleEndian)

    creator = next(t for t in read_dicom_tags(path)["tags"] if t["tag"] == "0009,0010")

    assert creator["vr"] == "LO"
    assert creator["value"] == "ACME 1.0"
    assert creator["binary_length"] is None


def test_long_sequences_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(imaging_tags, "MAX_SEQUENCE_ITEMS", 2)

    def build(ds):
        ds.AnatomicRegionSequence = Sequence([Dataset() for _ in range(3)])

    result = read_dicom_tags(_file(tmp_path, build))

    assert len(_by_keyword(result["tags"])["AnatomicRegionSequence"]["items"]) == 2
    assert result["truncated"] is True


def test_tag_count_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(imaging_tags, "MAX_TAGS", 3)

    result = read_dicom_tags(write(tmp_path / "a.dcm", dicom_bytes()))

    assert len(result["tags"]) == 3
    assert result["truncated"] is True


def test_non_dicom_file_raises(tmp_path):
    with pytest.raises(InvalidDicomError):
        read_dicom_tags(write(tmp_path / "a.dcm", b"not dicom"))
