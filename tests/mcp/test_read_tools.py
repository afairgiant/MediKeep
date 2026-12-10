"""list_records and get_record: what they return, and what they never reveal."""

# pylint: disable=redefined-outer-name,unused-argument

import json
import re
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.mcp import server as mcp_server
from app.mcp.ids import PREFIXES, encode_id
from app.mcp.link_pairs import tables_of
from app.mcp.registry import DOCUMENT_FIELDS, DOCUMENT_KIND, KINDS, REGISTRY, scope_of
from app.mcp.scopes import CATEGORIES
from app.models.activity_log import ActionType, ActivityLog, ActorType
from app.models.clinical import Encounter, Immunization, Symptom, SymptomOccurrence
from app.models.files import EntityFile
from app.models.imaging import ImagingStudy
from app.models.models import PatientShare
from app.models.practice import Practice
from tests.mcp.conftest import (
    JsonLog,
    call_tool,
    grant_access,
    make_patient,
    tool_data,
    tool_error,
)
from tests.mcp.factories import READ_EVERYTHING, make_records
from tests.utils.two_factor import make_user

DIRECTORY_KINDS = ("practitioners", "pharmacies", "practices")


PATIENT_KINDS = [kind for kind in KINDS if kind not in DIRECTORY_KINDS]


def _expected_keys(kind, detail=False):
    """Every key an output of this kind may have, from the registry's allowlist."""
    if kind == DOCUMENT_KIND:
        return {"id", *DOCUMENT_FIELDS, "uploaded_at", "attached_to"}
    spec = REGISTRY[kind]
    keys = {"id", "updated_at", *spec.fields}
    keys |= set(spec.computed or {}) | {ref.key for ref in spec.refs}
    if detail:
        keys |= set(spec.detail_fields) | {child.key for child in spec.children}
        if spec.patient_scoped:
            keys.add("patient_id")
        if tables_of(kind):
            # A full record also shows its links, to the kinds the token can read
            keys.add("links")
    return keys


def _real_record(world, kind):
    if kind in DIRECTORY_KINDS:
        return world.directory[kind]
    return world.records[kind]


@pytest.fixture
def others(world, db_session):
    """Records in patients the token must never reach."""
    neighbour = make_user(db_session, "neighbour")
    foreign_patient = make_patient(db_session, neighbour, "Foreign")
    shared_patient = make_patient(db_session, neighbour, "Shared")
    db_session.add(
        PatientShare(
            patient_id=shared_patient.id,
            shared_by_user_id=neighbour.id,
            shared_with_user_id=world.user.id,
            permission_level="edit",
            is_active=True,
        )
    )
    db_session.commit()
    second_patient = make_patient(db_session, world.user, "Second")
    empty_patient = make_patient(db_session, world.user, "Empty")
    return SimpleNamespace(
        foreign_patient=foreign_patient,
        shared_patient=shared_patient,
        second_patient=second_patient,
        empty_patient=empty_patient,
        foreign=make_records(db_session, foreign_patient, world.directory),
        shared=make_records(db_session, shared_patient, world.directory),
        second=make_records(db_session, second_patient, world.directory),
    )


class TestEveryKind:
    @pytest.mark.parametrize("kind", KINDS)
    def test_a_list_shows_exactly_the_allowlisted_fields(self, world, kind):
        page = tool_data(world.client, world.secret, "list_records", {"category": kind})

        assert page["category"] == kind
        assert page["total"] >= 1 and page["next_cursor"] is None
        for item in page["items"]:
            assert set(item) == _expected_keys(kind)
            assert item["id"].startswith(PREFIXES[kind] + "_")

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_record_in_full_adds_long_text_and_inner_rows(self, world, kind):
        listed = tool_data(
            world.client, world.secret, "list_records", {"category": kind}
        )["items"][0]

        record = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": kind, "id": listed["id"]},
        )["record"]

        assert set(record) == _expected_keys(kind, detail=True)
        assert {k: v for k, v in record.items() if k in listed} == listed

    def test_long_text_and_inner_rows_only_in_the_full_record(self, world):
        listed = tool_data(
            world.client, world.secret, "list_records", {"category": "imaging_studies"}
        )["items"][0]
        record = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "imaging_studies", "id": listed["id"]},
        )["record"]

        assert "report_text" not in listed
        assert record["report_text"] == "No acute findings."

        lab = tool_data(
            world.client, world.secret, "list_records", {"category": "lab_results"}
        )["items"][0]
        assert "components" not in lab
        full = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "lab_results", "id": lab["id"]},
        )["record"]
        assert [c["test_name"] for c in full["components"]] == ["LDL cholesterol"]

    @pytest.mark.parametrize(
        "kind, needle",
        [
            ("documents", "/secret/uploads"),
            ("documents", "777"),
            ("vitals", "device-sync"),
            ("imaging_studies", "1.2.840.99999"),
        ],
    )
    def test_internal_columns_never_appear(self, world, kind, needle):
        listed = call_tool(
            world.client, world.secret, "list_records", {"category": kind}
        )
        item_id = listed["structuredContent"]["items"][0]["id"]
        full = call_tool(
            world.client, world.secret, "get_record", {"category": kind, "id": item_id}
        )

        assert needle not in str(listed) and needle not in str(full)

    def test_values_are_typed_and_dated_in_iso(self, world):
        vitals = tool_data(
            world.client, world.secret, "list_records", {"category": "vitals"}
        )["items"][0]

        assert vitals["weight"] == 172.5
        assert vitals["recorded_date"] == "2024-07-04T09:30:00Z"
        assert vitals["updated_at"].endswith("Z")

    def test_lists_never_set_are_empty_lists(self, world, db_session):
        db_session.query(Symptom).update(
            {Symptom.tags: None, Symptom.typical_triggers: None}
        )
        db_session.query(SymptomOccurrence).update(
            {
                SymptomOccurrence.triggers: None,
                SymptomOccurrence.relief_methods: None,
                SymptomOccurrence.associated_symptoms: None,
            }
        )
        db_session.query(ImagingStudy).update({ImagingStudy.modalities: None})
        db_session.query(Practice).update({Practice.locations: None})
        db_session.commit()

        def full(kind):
            record_id = encode_id(world.token.id, kind, _real_record(world, kind).id)
            return tool_data(
                world.client,
                world.secret,
                "get_record",
                {"category": kind, "id": record_id},
            )["record"]

        symptom = full("symptoms")
        assert symptom["tags"] == [] and symptom["typical_triggers"] == []
        occurrence = symptom["occurrences"][0]
        assert occurrence["triggers"] == []
        assert occurrence["relief_methods"] == []
        assert occurrence["associated_symptoms"] == []
        assert full("imaging_studies")["modalities"] == []
        assert full("practices")["locations"] == []

    def test_a_patient_with_no_records_gets_an_empty_page(self, world, others):
        _, secret = world.token_with(None, patients=[others.empty_patient])

        page = tool_data(
            world.client, secret, "list_records", {"category": "allergies"}
        )

        assert page == {
            "category": "allergies",
            "items": [],
            "total": 0,
            "next_cursor": None,
        }

    def test_a_record_without_a_patient_is_never_listed(self, world, db_session):
        db_session.add(
            Immunization(vaccine_name="Orphan", date_administered=date(2020, 1, 1))
        )
        db_session.commit()

        page = tool_data(
            world.client, world.secret, "list_records", {"category": "immunizations"}
        )

        assert [i["vaccine_name"] for i in page["items"]] == ["Influenza"]


def _denial_cases(world, others, kind):
    """Calls that must all read exactly like a record that does not exist."""
    token = world.token
    real = _real_record(world, kind)
    scope = scope_of(kind)
    cases = {
        "nonexistent": (world.secret, encode_id(token.id, kind, 987654)),
        "forged": (world.secret, f"{PREFIXES[kind]}_{'A' * 40}"),
        "junk": (world.secret, "not-an-id"),
        "wrong prefix": (
            world.secret,
            encode_id(token.id, "patient", real.id),
        ),
    }
    _, other_secret = world.token_with(None, name="Other")
    cases["another token's id"] = (other_secret, encode_id(token.id, kind, real.id))
    narrow, narrow_secret = world.token_with(
        {c: "read" for c in CATEGORIES if c != scope}, name="Without"
    )
    cases["category none in the token"] = (
        narrow_secret,
        encode_id(narrow.id, kind, real.id),
    )
    if kind not in DIRECTORY_KINDS:
        for label, held in (
            ("another user's record", others.foreign),
            ("a shared patient's record", others.shared),
            ("a patient outside the token", others.second),
        ):
            record = held[DOCUMENT_KIND if kind == DOCUMENT_KIND else kind]
            cases[label] = (world.secret, encode_id(token.id, kind, record.id))
    if kind == DOCUMENT_KIND:
        parentless, parentless_secret = world.token_with(
            {"documents": "read", "medications": "read"}, name="No lab"
        )
        cases["parent record unreadable"] = (
            parentless_secret,
            encode_id(parentless.id, kind, world.records["documents"].id),
        )
    return cases


class TestOneNotFoundForEverything:
    @pytest.mark.parametrize("kind", KINDS)
    def test_every_denial_reads_like_a_missing_record(self, world, others, kind):
        cases = _denial_cases(world, others, kind)
        secret, record_id = cases.pop("nonexistent")
        baseline = call_tool(
            world.client, secret, "get_record", {"category": kind, "id": record_id}
        )
        assert baseline["isError"] is True
        assert baseline["content"][0]["text"].endswith(
            "record could not be found or does not exist."
        )

        for label, (secret, record_id) in cases.items():
            result = call_tool(
                world.client, secret, "get_record", {"category": kind, "id": record_id}
            )
            assert result == baseline, label

        # And when the user's own access matrix takes the category away afterwards
        real = _real_record(world, kind)
        world.set_matrix({c: "read" for c in CATEGORIES if c != scope_of(kind)})
        result = call_tool(
            world.client,
            world.secret,
            "get_record",
            {"category": kind, "id": encode_id(world.token.id, kind, real.id)},
        )
        assert result == baseline, "category none in the matrix"

    @pytest.mark.parametrize("kind", PATIENT_KINDS)
    def test_every_denied_list_reads_like_an_empty_patient(self, world, others, kind):
        _, empty_secret = world.token_with(None, patients=[others.empty_patient])
        baseline = call_tool(
            world.client, empty_secret, "list_records", {"category": kind}
        )
        assert baseline["structuredContent"]["items"] == []

        _, narrow_secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != scope_of(kind)}, name="Without"
        )
        result = call_tool(
            world.client, narrow_secret, "list_records", {"category": kind}
        )
        assert result == baseline, "category none in the token"

        world.set_matrix({c: "read" for c in CATEGORIES if c != scope_of(kind)})
        result = call_tool(
            world.client, world.secret, "list_records", {"category": kind}
        )
        assert result == baseline, "category none in the matrix"

    @pytest.mark.parametrize("kind", PATIENT_KINDS)
    def test_every_unusable_patient_id_gives_the_same_error(
        self, world, others, db_session, kind
    ):
        token = world.token

        def listed(secret, patient_id):
            return call_tool(
                world.client,
                secret,
                "list_records",
                {"category": kind, "patient_id": patient_id},
            )

        baseline = listed(world.secret, f"pat_{'A' * 40}")  # forged
        assert baseline["isError"] is True
        assert baseline["content"][0]["text"] == (
            "Patient could not be found or does not exist."
        )

        for label, patient in (
            ("a patient outside the token", others.second_patient),
            ("another user's patient", others.foreign_patient),
            ("a shared patient", others.shared_patient),
        ):
            result = listed(world.secret, encode_id(token.id, "patient", patient.id))
            assert result == baseline, label

        own = encode_id(token.id, "patient", world.patient.id)
        assert listed(world.secret, "not-an-id") == baseline, "junk"
        _, other_secret = world.token_with(None, name="Other")
        assert listed(other_secret, own) == baseline, "another token's id"

        anonymous, anonymous_secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != "patient"}, name="Anonymous"
        )
        named = encode_id(anonymous.id, "patient", world.patient.id)
        assert listed(anonymous_secret, named) == baseline, "no patient:read"

        # A token that cannot read the category learns no more from a bad id
        narrow, narrow_secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != scope_of(kind)}, name="Without"
        )
        assert listed(narrow_secret, f"pat_{'A' * 40}") == baseline, "unreadable kind"

        # A patient the token holds, but the user no longer owns
        two, two_secret = world.token_with(
            None, patients=[world.patient, others.second_patient], name="Two"
        )
        others.second_patient.owner_user_id = others.foreign_patient.owner_user_id
        db_session.commit()
        lost = encode_id(two.id, "patient", others.second_patient.id)
        assert listed(two_secret, lost) == baseline, "no longer owned"

    def test_documents_need_a_readable_parent(self, world):
        _, parentless_secret = world.token_with({"documents": "read"}, name="Alone")
        _, medication_secret = world.token_with(
            {"documents": "read", "medications": "read"}, name="Some"
        )

        alone = tool_data(
            world.client, parentless_secret, "list_records", {"category": "documents"}
        )
        some = tool_data(
            world.client, medication_secret, "list_records", {"category": "documents"}
        )
        everything = tool_data(
            world.client, world.secret, "list_records", {"category": "documents"}
        )

        assert alone == {
            "category": "documents",
            "items": [],
            "total": 0,
            "next_cursor": None,
        }
        assert [d["file_name"] for d in some["items"]] == ["label.png"]
        assert some["total"] == 1
        assert {d["file_name"] for d in everything["items"]} == {
            "label.png",
            "lipids.pdf",
        }

    def test_a_document_says_which_record_it_is_attached_to(self, world):
        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "documents",
                "filters": [{"field": "file_name", "op": "eq", "value": "label.png"}],
            },
        )
        attached = page["items"][0]["attached_to"]

        assert attached["category"] == "medications"
        medication = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "medications", "id": attached["id"]},
        )["record"]
        assert medication["medication_name"] == "Lisinopril"

    def test_a_document_attached_to_a_visit_names_its_parent_visits(
        self, world, db_session
    ):
        visit = world.records["visits"]
        db_session.add(
            EntityFile(
                entity_type="visit",
                entity_id=visit.id,
                file_name="summary.pdf",
                file_path="/secret/uploads/summary.pdf",
                file_type="application/pdf",
                file_size=64,
                uploaded_at=datetime(2024, 5, 5, 12, 0),
                storage_backend="local",
                sync_status="synced",
            )
        )
        db_session.commit()

        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "documents",
                "filters": [{"field": "file_name", "op": "eq", "value": "summary.pdf"}],
            },
        )
        attached = page["items"][0]["attached_to"]

        assert attached["category"] == "visits"
        assert attached["id"].startswith("visit_")
        record = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "visits", "id": attached["id"]},
        )["record"]
        assert record["reason"] == visit.reason

    def test_a_document_names_its_storage_backend_and_no_external_id(
        self, world, db_session
    ):
        stored = world.records["documents"]
        stored.storage_backend = "paperless"
        stored.paperless_document_id = "external-document-4821"
        db_session.commit()

        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "documents",
                "filters": [
                    {"field": "storage_backend", "op": "eq", "value": "paperless"}
                ],
            },
        )
        record = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "documents", "id": page["items"][0]["id"]},
        )["record"]

        assert [d["file_name"] for d in page["items"]] == ["lipids.pdf"]
        assert record["storage_backend"] == "paperless"
        assert "external-document-4821" not in json.dumps([page, record])


class TestNestedRecords:
    def _medication(self, world, secret):
        item = tool_data(
            world.client, secret, "list_records", {"category": "medications"}
        )["items"][0]
        return item

    def test_a_practitioner_and_pharmacy_appear_with_directory_read(self, world):
        medication = self._medication(world, world.secret)

        assert medication["practitioner"]["name"] == "Dr. Ada Lovelace"
        assert medication["pharmacy"]["name"] == "Corner Pharmacy"
        doctor = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "practitioners", "id": medication["practitioner"]["id"]},
        )["record"]
        assert doctor["specialty"] == "Cardiology"
        assert doctor["linked_practice"]["name"] == "Heart Clinic"

    def test_without_directory_read_the_keys_are_absent_not_null(self, world):
        _, secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != "directory"}, name="No directory"
        )

        medication = self._medication(world, secret)

        assert "practitioner" not in medication and "pharmacy" not in medication
        assert medication["medication_name"] == "Lisinopril"

    def test_a_missing_link_is_null_when_the_target_is_readable(
        self, world, db_session
    ):
        record = world.records["medications"]
        record.practitioner_id = None
        db_session.commit()

        medication = self._medication(world, world.secret)

        assert medication["practitioner"] is None

    def test_an_imaging_study_links_only_its_practitioner(self, world):
        record_id = encode_id(
            world.token.id, "imaging_studies", world.records["imaging_studies"].id
        )

        study = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "imaging_studies", "id": record_id},
        )["record"]

        assert study["practitioner"]["name"] == "Dr. Ada Lovelace"
        assert "procedure" not in study and "encounter" not in study

    def test_a_linked_condition_needs_condition_read(self, world):
        _, secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != "conditions"}, name="No conditions"
        )

        with_access = tool_data(
            world.client, world.secret, "list_records", {"category": "treatments"}
        )["items"][0]
        without = tool_data(
            world.client, secret, "list_records", {"category": "treatments"}
        )["items"][0]

        assert with_access["condition"]["name"] == "Hypertension"
        assert "condition" not in without

    def test_a_link_into_another_patients_record_is_not_followed(
        self, world, others, db_session
    ):
        treatment = world.records["treatments"]
        treatment.condition_id = others.foreign["conditions"].id
        db_session.commit()

        listed = tool_data(
            world.client, world.secret, "list_records", {"category": "treatments"}
        )["items"][0]

        assert listed["condition"] is None
        assert "Hypertension" not in str(listed)

    def test_a_link_into_another_patient_of_the_same_token_is_not_followed(
        self, world, others, db_session
    ):
        treatment = world.records["treatments"]
        treatment.condition_id = others.second["conditions"].id
        db_session.commit()
        token, secret = world.token_with(
            None, patients=[world.patient, others.second_patient], name="Two"
        )

        listed = tool_data(
            world.client,
            secret,
            "list_records",
            {
                "category": "treatments",
                "patient_id": encode_id(token.id, "patient", world.patient.id),
            },
        )["items"][0]

        assert listed["condition"] is None

    def test_the_shared_injury_type_name_is_shown_inline(self, world):
        injury = tool_data(
            world.client, world.secret, "list_records", {"category": "injuries"}
        )["items"][0]

        assert injury["injury_type"] == "Fracture"


class TestInsuranceFields:
    def test_member_and_group_ids_need_insurance_read(self, world):
        _, secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != "insurance"}, name="No insurance"
        )
        everything = ""
        for kind in KINDS:
            everything += str(
                call_tool(world.client, secret, "list_records", {"category": kind})
            )

        assert "MEMBER-7788" not in everything and "GRP-55" not in everything
        shown = tool_data(
            world.client, world.secret, "list_records", {"category": "insurance"}
        )["items"][0]
        assert shown["member_id"] == "MEMBER-7788"


class TestWhichPatient:
    def test_a_token_for_several_patients_must_say_which(self, world, others):
        _, secret = world.token_with(
            None, patients=[world.patient, others.second_patient], name="Two"
        )

        message = tool_error(
            world.client, secret, "list_records", {"category": "allergies"}
        )

        assert "patient_id is required" in message

    def test_each_patient_has_its_own_records(self, world, others):
        token, secret = world.token_with(
            None, patients=[world.patient, others.second_patient], name="Two"
        )
        first = tool_data(
            world.client,
            secret,
            "list_records",
            {
                "category": "allergies",
                "patient_id": encode_id(token.id, "patient", world.patient.id),
            },
        )
        second = tool_data(
            world.client,
            secret,
            "list_records",
            {
                "category": "allergies",
                "patient_id": encode_id(token.id, "patient", others.second_patient.id),
            },
        )

        assert first["total"] == 1 and second["total"] == 1
        assert first["items"][0]["id"] != second["items"][0]["id"]

    def test_losing_patient_read_fails_closed_for_several_patients(self, world, others):
        _, secret = world.token_with(
            None, patients=[world.patient, others.second_patient], name="Two"
        )
        world.set_matrix({c: "read" for c in CATEGORIES if c != "patient"})

        page = tool_data(
            world.client, secret, "list_records", {"category": "allergies"}
        )

        assert page["items"] == [] and page["total"] == 0

    def test_a_record_names_its_patient_only_with_patient_read(self, world):
        listed = tool_data(
            world.client, world.secret, "list_records", {"category": "allergies"}
        )["items"][0]
        _, no_patient_secret = world.token_with(
            {c: "read" for c in CATEGORIES if c != "patient"}, name="Anonymous"
        )
        other_listed = tool_data(
            world.client, no_patient_secret, "list_records", {"category": "allergies"}
        )["items"][0]

        # No patient:read, so no patient id anywhere; the id is also this token's own
        with_name = tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "allergies", "id": listed["id"]},
        )["record"]
        without_name = tool_data(
            world.client,
            no_patient_secret,
            "get_record",
            {"category": "allergies", "id": other_listed["id"]},
        )["record"]
        assert with_name["patient_id"].startswith("pat_")
        assert "patient_id" not in without_name

    def test_directory_kinds_ignore_the_patient(self, world):
        page = tool_data(
            world.client,
            world.secret,
            "list_records",
            {"category": "pharmacies", "patient_id": "pat_whatever"},
        )

        assert page["total"] == 1


class TestAudit:
    def _agent_entries(self, db):
        db.expire_all()
        return (
            db.query(ActivityLog)
            .filter(ActivityLog.actor_type == ActorType.MCP)
            .order_by(ActivityLog.id)
            .all()
        )

    def test_a_list_is_tied_to_its_patient_but_names_no_record(self, world, db_session):
        tool_data(
            world.client, world.secret, "list_records", {"category": "medications"}
        )

        (entry,) = self._agent_entries(db_session)

        assert entry.action == ActionType.VIEWED
        assert entry.entity_type == "medication"
        assert entry.patient_id == world.patient.id
        assert entry.entity_id is None
        assert entry.mcp_token_id == world.token.id
        assert entry.event_metadata["returned"] == 1
        assert "Lisinopril" not in entry.description

    def test_opening_a_record_names_it_and_its_patient(self, world, db_session):
        listed = tool_data(
            world.client, world.secret, "list_records", {"category": "allergies"}
        )["items"][0]
        tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": "allergies", "id": listed["id"]},
        )

        entry = self._agent_entries(db_session)[-1]

        assert entry.entity_id == world.records["allergies"].id
        assert entry.patient_id == world.patient.id

    def test_document_entries_say_only_metadata_was_read(self, world, db_session):
        listed = tool_data(
            world.client, world.secret, "list_records", {"category": DOCUMENT_KIND}
        )["items"][0]
        tool_data(
            world.client,
            world.secret,
            "get_record",
            {"category": DOCUMENT_KIND, "id": listed["id"]},
        )

        listing, viewing = self._agent_entries(db_session)

        assert listing.description == "Agent listed documents"
        assert viewing.description == "Agent viewed document metadata"
        assert viewing.entity_type == "entity_file"

    def test_the_directory_is_not_tied_to_a_patient(self, world, db_session):
        tool_data(
            world.client, world.secret, "list_records", {"category": "practitioners"}
        )

        (entry,) = self._agent_entries(db_session)

        assert entry.entity_type == "practitioner"
        assert entry.patient_id is None

    def test_a_denied_call_is_not_an_activity_entry_but_is_a_security_event(
        self, world, others, db_session
    ):
        log = JsonLog()
        real = others.foreign["allergies"]
        mcp_server.security_logger.addHandler(log)
        try:
            call_tool(
                world.client,
                world.secret,
                "get_record",
                {
                    "category": "allergies",
                    "id": encode_id(world.token.id, "allergies", real.id),
                },
            )
            call_tool(
                world.client,
                world.secret,
                "list_records",
                {
                    "category": "allergies",
                    "patient_id": encode_id(
                        world.token.id, "patient", others.foreign_patient.id
                    ),
                },
            )
        finally:
            mcp_server.security_logger.removeHandler(log)

        assert self._agent_entries(db_session) == []
        # As security.log gets them: the formatter drops any field it does not list
        denials = [x for x in log.lines if x.get("event") == "mcp_access_denied"]
        assert [
            (x["category"], x["mcp_tool"], x["mcp_record_kind"], x["mcp_denial_reason"])
            for x in denials
        ] == [
            ("security", "get_record", "allergies", "not_found_or_not_allowed"),
            ("security", "list_records", "allergies", "patient_not_in_token"),
        ]
        assert all(x["user_id"] == str(world.user.id) for x in denials)
        assert all(x["mcp_token_id"] == str(world.token.id) for x in denials)

    def test_a_denied_call_is_never_tied_to_a_patient(self, world, others, db_session):
        call_tool(
            world.client,
            world.secret,
            "list_records",
            {
                "category": "allergies",
                "patient_id": encode_id(
                    world.token.id, "patient", others.second_patient.id
                ),
            },
        )

        assert (
            db_session.query(ActivityLog)
            .filter(ActivityLog.patient_id == others.second_patient.id)
            .count()
            == 0
        )


class TestCounts:
    def test_totals_count_only_what_the_token_can_see(self, world, others):
        page = tool_data(
            world.client, world.secret, "list_records", {"category": "allergies"}
        )

        # The other patients each hold an allergy too
        assert page["total"] == 1


INTERNAL = re.compile(
    r"(_id$|^id$|uid$|path|paperless|papra|password|token|secret|reminder|owner|"
    r"import_source|sync|storage|uploaded_by)"
)


# Deliberate exceptions: the insurance member id is what that scope is for, and a
# document says which system holds it, without a path or an external id
INTENDED = {"insurance.member_id", "documents.storage_backend"}


class TestTheAllowlistsStayClean:
    """A column that links, locates, syncs or authenticates is never an output field."""

    def test_no_kind_lists_an_internal_column(self):
        offenders = []
        for kind, spec in REGISTRY.items():
            names = [*spec.fields, *spec.detail_fields]
            for child in spec.children:
                names += child.fields
            offenders += [f"{kind}.{n}" for n in names if INTERNAL.search(n)]
        offenders += [f"documents.{n}" for n in DOCUMENT_FIELDS if INTERNAL.search(n)]

        assert not set(offenders) - INTENDED

    def test_a_document_shows_metadata_only(self):
        assert DOCUMENT_FIELDS == (
            "file_name",
            "file_type",
            "file_size",
            "description",
            "category",
            "storage_backend",
        )
