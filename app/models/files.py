from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)

from .base import Base, get_utc_now
from .types import UtcDateTime


class EntityFile(Base):
    """
    Generic file management for all entity types.
    Supports lab-results, insurance, visits, procedures, and future entity types.
    """

    __tablename__ = "entity_files"

    id = Column(Integer, primary_key=True)
    entity_type = Column(
        String(50), nullable=False
    )  # 'lab-result', 'insurance', 'visit', 'procedure'
    entity_id = Column(Integer, nullable=False)  # Foreign key to the entity
    file_name = Column(String(255), nullable=False)  # Original filename
    file_path = Column(String(500), nullable=False)  # Path to file on server
    file_type = Column(String(100), nullable=False)  # MIME type or extension
    file_size = Column(Integer, nullable=True)  # Size in bytes
    description = Column(Text, nullable=True)  # Optional description
    category = Column(
        String(100), nullable=True
    )  # File category (result, report, card, etc.)
    uploaded_at = Column(UtcDateTime, nullable=False)  # Upload timestamp

    # Storage backend tracking
    storage_backend = Column(
        String(20), default="local", nullable=False
    )  # 'local', 'paperless', or 'papra'
    paperless_document_id = Column(
        String(255), nullable=True
    )  # ID in paperless-ngx system
    paperless_task_uuid = Column(
        String(255), nullable=True
    )  # UUID of the task in paperless-ngx system
    # Digests of the uploaded bytes, to find the document when its task can't be read.
    # Paperless-ngx 3.x stores a document's checksum as SHA-256, 2.x as MD5.
    paperless_sha256 = Column(String(64), nullable=True)
    paperless_md5 = Column(String(32), nullable=True)

    # Papra integration fields
    papra_document_id = Column(String(255), nullable=True)  # ID in Papra system
    papra_organization_id = Column(
        String(255), nullable=True
    )  # Organization ID in Papra system

    # Whose Paperless or Papra holds the document; NULL when the uploader is unknown or deleted
    uploaded_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    sync_status = Column(
        String(20), default="synced", nullable=False
    )  # 'synced', 'pending', 'processing', 'failed', 'missing'
    last_sync_at = Column(UtcDateTime, nullable=True)  # Last successful sync timestamp

    created_at = Column(UtcDateTime, nullable=False, default=get_utc_now)
    updated_at = Column(
        UtcDateTime, nullable=False, default=get_utc_now, onupdate=get_utc_now
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_entity_type_id", "entity_type", "entity_id"),
        Index("idx_category", "category"),
        Index("idx_uploaded_at", "uploaded_at"),
        Index("idx_created_at", "created_at"),
        Index("idx_storage_backend", "storage_backend"),
        Index("idx_paperless_document_id", "paperless_document_id"),
        Index("idx_papra_document_id", "papra_document_id"),
        Index("idx_sync_status", "sync_status"),
        Index("idx_entity_files_uploaded_by_user_id", "uploaded_by_user_id"),
    )


class BackupRecord(Base):
    """
    Represents a backup record for tracking backup operations.
    """

    __tablename__ = "backup_records"

    id = Column(Integer, primary_key=True)
    backup_type = Column(String, nullable=False)  # 'full', 'database', 'files'
    status = Column(String, nullable=False)  # 'created', 'failed', 'verified'
    file_path = Column(String, nullable=False)  # Path to the backup file
    created_at = Column(UtcDateTime, default=get_utc_now, nullable=False)
    size_bytes = Column(Integer, nullable=True)  # Size of backup file in bytes
    description = Column(Text, nullable=True)  # Optional description

    # Optional metadata
    compression_used = Column(Boolean, default=False, nullable=False)
    checksum = Column(String, nullable=True)  # File checksum for integrity verification
