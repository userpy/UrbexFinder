from sqlalchemy import (Column, Integer, String, Text, Float, Boolean, Date, DateTime,
                        ForeignKey, UniqueConstraint, CheckConstraint, Index, Computed, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import UserDefinedType
from infrastructure.db.models import Base


class Point4326(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return 'geometry(Point,4326)'


class Building(Base):
    __tablename__ = 'renovation_buildings'
    __table_args__ = (
        CheckConstraint("status IN ('unknown','planned','in_progress','completed')", name='renovation_status'),
        CheckConstraint('latitude BETWEEN 54.9 AND 56.5 AND longitude BETWEEN 36.7 AND 38.3', name='renovation_moscow_coordinates'),
        CheckConstraint("completed_at IS NULL OR status = 'completed'", name='renovation_completion'),
        CheckConstraint("NOT demolished OR status = 'completed'", name='renovation_demolition'),
        Index('ix_renovation_location', 'location', postgresql_using='gist'),
        Index('ix_renovation_filters', 'demolished', 'status', 'district', 'area'),
    )
    id = Column(Integer, primary_key=True)
    address = Column(Text, nullable=False)
    normalized_address = Column(Text, nullable=False, unique=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    location = Column(Point4326(), Computed('ST_SetSRID(ST_MakePoint(longitude, latitude),4326)', persisted=True))
    district = Column(String(100), nullable=False)  # Administrative district / округ
    area = Column(String(150), nullable=False)  # Municipal area / район
    status = Column(String(20), nullable=False)
    status_is_inferred = Column(Boolean, nullable=False, server_default='false')
    planned_period = Column(String(150))
    completed_at = Column(Date)
    demolished = Column(Boolean, nullable=False, default=False)
    source = Column(String(80), nullable=False)
    source_url = Column(Text, nullable=False)
    original_url = Column(Text, nullable=False)
    evidence = Column(Text, nullable=False)
    coordinates_source_url = Column(Text, nullable=False)
    source_verified_at = Column(DateTime(timezone=True), nullable=False)
    last_checked_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SourceRecord(Base):
    __tablename__ = 'renovation_source_records'
    __table_args__ = (UniqueConstraint('source', 'source_id'),)
    id = Column(Integer, primary_key=True)
    building_id = Column(Integer, ForeignKey('renovation_buildings.id'), nullable=False, index=True)
    source = Column(String(80), nullable=False)
    source_id = Column(String(150), nullable=False)
    source_verified_at = Column(DateTime(timezone=True), nullable=False)
    last_checked_at = Column(DateTime(timezone=True), nullable=False)
    payload = Column(JSONB, nullable=False)


class History(Base):
    __tablename__ = 'renovation_history'
    id = Column(Integer, primary_key=True)
    building_id = Column(Integer, ForeignKey('renovation_buildings.id'), nullable=False, index=True)
    previous_status = Column(String(20))
    status = Column(String(20), nullable=False)
    status_is_inferred = Column(Boolean, nullable=False, server_default='false')
    previous_demolished = Column(Boolean)
    demolished = Column(Boolean, nullable=False)
    source = Column(String(80), nullable=False)
    source_url = Column(Text, nullable=False)
    original_url = Column(Text, nullable=False)
    evidence = Column(Text, nullable=False)
    source_verified_at = Column(DateTime(timezone=True), nullable=False)
    detected_at = Column(DateTime(timezone=True), nullable=False)


class SyncState(Base):
    __tablename__ = 'renovation_sync_state'
    source = Column(String(80), primary_key=True)
    last_attempt_at = Column(DateTime(timezone=True))
    last_success_at = Column(DateTime(timezone=True))
    next_attempt_at = Column(DateTime(timezone=True))
    error = Column(Text)
    imported = Column(Integer, nullable=False, default=0)
    skipped = Column(Integer, nullable=False, default=0)


class RenovationSyncSettings(Base):
    __tablename__ = 'renovation_sync_settings'
    __table_args__ = (
        CheckConstraint('id = 1', name='renovation_sync_settings_singleton'),
        CheckConstraint(
            'interval_minutes BETWEEN 1 AND 10080',
            name='renovation_sync_interval_minutes',
        ),
    )
    id = Column(Integer, primary_key=True)
    interval_minutes = Column(Integer, nullable=False, default=1440, server_default='1440')
