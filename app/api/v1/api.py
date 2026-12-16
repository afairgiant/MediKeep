from fastapi import APIRouter

from app.api.v1 import admin
from app.api.v1.admin import mcp as admin_mcp
from app.api.v1.endpoints import (
    allergy,
    auth,
    blood_donation,
    condition,
    custom_reports,
    emergency_contact,
    encounter,
    entity_file,
    export,
    family_history_sharing,
    family_member,
    features,
    frontend_logs,
    health_record_import,
    imaging_study,
    immunization,
    injury,
    injury_type,
    insurance,
    invitations,
    lab_result,
    lab_result_file,
    lab_test_component,
    mcp_access,
    medical_equipment,
    medical_specialty,
    medication,
    notifications,
    paperless,
    papra,
    patient_management,
    patient_sharing,
    patients,
    pharmacy,
    practice,
    practitioner,
    procedure,
    search,
    sso,
    standardized_tests,
    standardized_vaccine,
    symptom,
    system,
    tags,
    treatment,
    two_factor,
    users,
    utils,
    vitals,
)

api_router = APIRouter()

# Include all endpoint routers
api_router.include_router(auth.router, prefix="/auth", tags=["authentication"])
api_router.include_router(sso.router)  # SSO routes already have /auth/sso prefix
api_router.include_router(
    two_factor.auth_router, prefix="/auth/two-factor", tags=["two-factor"]
)
# Before users.router; its own first dependency answers 404 while the MCP flag is off
api_router.include_router(
    mcp_access.router, prefix="/users/me/mcp", tags=["mcp-access"]
)
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(
    two_factor.account_router, prefix="/users/me", tags=["two-factor"]
)
api_router.include_router(patients.router, prefix="/patients", tags=["patients"])

# V1 Patient Management and Sharing
api_router.include_router(
    patient_management.router,
    prefix="/patient-management",
    tags=["v1-patient-management"],
)
api_router.include_router(
    patient_sharing.router, prefix="/patient-sharing", tags=["v1-patient-sharing"]
)

# V1.5 Family History Sharing and Invitations
api_router.include_router(
    family_history_sharing.router,
    prefix="/family-history-sharing",
    tags=["family-history-sharing"],
)
api_router.include_router(
    invitations.router, prefix="/invitations", tags=["invitations"]
)
api_router.include_router(
    lab_result.router, prefix="/lab-results", tags=["lab-results"]
)
api_router.include_router(
    lab_result_file.router, prefix="/lab-result-files", tags=["lab-result-files"]
)
api_router.include_router(
    lab_test_component.router,
    prefix="/lab-test-components",
    tags=["lab-test-components"],
)
api_router.include_router(
    entity_file.router, prefix="/entity-files", tags=["entity-files"]
)

# Search endpoint
api_router.include_router(search.router, prefix="/search", tags=["search"])

# Standardized tests (LOINC)
api_router.include_router(
    standardized_tests.router, prefix="/standardized-tests", tags=["standardized-tests"]
)

# Standardized vaccines (WHO PCMT + curated)
api_router.include_router(
    standardized_vaccine.router,
    prefix="/standardized-vaccines",
    tags=["standardized-vaccines"],
)

# Cross-entity tag management
api_router.include_router(tags.router, prefix="/tags", tags=["tags"])

# Medical record endpoints
api_router.include_router(encounter.router, prefix="/encounters", tags=["encounters"])
api_router.include_router(condition.router, prefix="/conditions", tags=["conditions"])
api_router.include_router(
    emergency_contact.router, prefix="/emergency-contacts", tags=["emergency-contacts"]
)
api_router.include_router(
    family_member.router, prefix="/family-members", tags=["family-members"]
)
api_router.include_router(
    immunization.router, prefix="/immunizations", tags=["immunizations"]
)
api_router.include_router(insurance.router, prefix="/insurances", tags=["insurance"])
api_router.include_router(procedure.router, prefix="/procedures", tags=["procedures"])
api_router.include_router(treatment.router, prefix="/treatments", tags=["treatments"])
api_router.include_router(
    medical_equipment.router, prefix="/medical-equipment", tags=["medical-equipment"]
)
api_router.include_router(
    blood_donation.router, prefix="/blood-donations", tags=["blood-donations"]
)
api_router.include_router(
    imaging_study.router, prefix="/imaging-studies", tags=["imaging-studies"]
)
api_router.include_router(allergy.router, prefix="/allergies", tags=["allergies"])
api_router.include_router(vitals.router, prefix="/vitals", tags=["vitals"])
api_router.include_router(symptom.router, prefix="/symptoms", tags=["symptoms"])
api_router.include_router(
    injury_type.router, prefix="/injury-types", tags=["injury-types"]
)
api_router.include_router(injury.router, prefix="/injuries", tags=["injuries"])

# Healthcare provider endpoints
api_router.include_router(
    practitioner.router, prefix="/practitioners", tags=["practitioners"]
)
api_router.include_router(pharmacy.router, prefix="/pharmacies", tags=["pharmacies"])
api_router.include_router(practice.router, prefix="/practices", tags=["practices"])
api_router.include_router(
    medical_specialty.router,
    prefix="/medical-specialties",
    tags=["medical-specialties"],
)
api_router.include_router(
    medication.router, prefix="/medications", tags=["medications"]
)

# Frontend logging endpoints
api_router.include_router(
    frontend_logs.router, prefix="/frontend-logs", tags=["frontend-logs"]
)

# Export endpoints
api_router.include_router(export.router, prefix="/export", tags=["export"])

# Health record import endpoints
api_router.include_router(
    health_record_import.router, prefix="/health-records", tags=["health-records"]
)

# Custom reports endpoints
api_router.include_router(
    custom_reports.router, prefix="/custom-reports", tags=["custom-reports"]
)

# Utils endpoints
api_router.include_router(utils.router)

# System endpoints
api_router.include_router(system.router, prefix="/system", tags=["system"])

# Deployment feature flags the UI reads
api_router.include_router(features.router, prefix="/features", tags=["features"])

# Paperless-ngx integration endpoints
api_router.include_router(paperless.router, prefix="/paperless", tags=["paperless"])

# Papra integration endpoints
api_router.include_router(papra.router, prefix="/papra", tags=["papra"])

# MCP admin endpoints: outside admin.router so the feature-flag check runs before
# authentication (see app/api/v1/admin/mcp.py). Registered first so no generic
# admin path can shadow it.
api_router.include_router(admin_mcp.router, prefix="/admin/mcp", tags=["admin-mcp"])

# Admin endpoints
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])

# Notification endpoints
api_router.include_router(
    notifications.router, prefix="/notifications", tags=["notifications"]
)
