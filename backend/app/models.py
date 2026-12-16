"""Every table. Plain string columns hold the closed sets (checked in code, see app/vocab.py),
which keeps migrations simple. JSONB holds lists such as amenities."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, created_col, new_id, now

ID = UUID(as_uuid=True)


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(ID, primary_key=True, default=new_id)


def fk(target: str, *, nullable: bool = True, ondelete: str = "SET NULL") -> Mapped[Any]:
    return mapped_column(ID, ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True)


def updated_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)


def sa_false() -> Any:
    return text("false")


def jlist() -> Mapped[list[Any]]:
    return mapped_column(JSONB, default=list, nullable=False)


def jdict() -> Mapped[dict[str, Any]]:
    return mapped_column(JSONB, default=dict, nullable=False)


# ---------------------------------------------------------------- team, roles, permissions


class Role(Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str] = mapped_column(String(64))
    permissions: Mapped[list[str]] = jlist()


class TeamMember(Base):
    __tablename__ = "team_members"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(ForeignKey("roles.name"), index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    cities: Mapped[list[str]] = jlist()
    title: Mapped[str | None] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- properties


class Developer(Base):
    __tablename__ = "developers"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(160), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[str] = mapped_column(String(16), default="demo", index=True)
    created_at: Mapped[datetime] = created_col()


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("developer_id", "name", "city"),)
    id: Mapped[uuid.UUID] = pk()
    developer_id: Mapped[uuid.UUID] = fk("developers.id", nullable=False, ondelete="CASCADE")
    name: Mapped[str] = mapped_column(String(160))
    country: Mapped[str] = mapped_column(String(64))
    city: Mapped[str] = mapped_column(String(80), index=True)
    locality: Mapped[str | None] = mapped_column(String(120))
    data_source: Mapped[str] = mapped_column(String(16), default="demo", index=True)
    created_at: Mapped[datetime] = created_col()
    developer: Mapped[Developer] = relationship(lazy="joined")


class Property(Base):
    __tablename__ = "properties"
    __table_args__ = (
        Index("ix_properties_search", "country", "city", "property_type", "listing_type"),
        Index(
            "ix_properties_location_coordinates",
            "latitude",
            "longitude",
            postgresql_where=text("latitude IS NOT NULL AND longitude IS NOT NULL"),
        ),
    )
    id: Mapped[uuid.UUID] = pk()
    property_code: Mapped[str] = mapped_column(String(40), unique=True)  # stable external id
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    developer_id: Mapped[uuid.UUID | None] = fk("developers.id")
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(64))
    city: Mapped[str] = mapped_column(String(80))
    locality: Mapped[str | None] = mapped_column(String(120), index=True)
    address: Mapped[str | None] = mapped_column(String(300))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    location_source: Mapped[str | None] = mapped_column(String(32))
    location_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    property_type: Mapped[str] = mapped_column(String(32))
    category: Mapped[str] = mapped_column(String(32))
    listing_type: Mapped[str] = mapped_column(String(8), default="sale")
    price_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    price_period: Mapped[str] = mapped_column(String(8), default="total")  # total | month
    price_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2), index=True)
    bedrooms: Mapped[int | None] = mapped_column(Integer)
    bathrooms: Mapped[int | None] = mapped_column(Integer)
    area: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    area_unit: Mapped[str] = mapped_column(String(8), default="sqft")
    carpet_area: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    built_up_area: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    furnishing: Mapped[str | None] = mapped_column(String(24))
    floor: Mapped[int | None] = mapped_column(Integer)
    total_floors: Mapped[int | None] = mapped_column(Integer)
    parking: Mapped[int | None] = mapped_column(Integer)
    construction_status: Mapped[str] = mapped_column(String(24))
    possession_date: Mapped[date | None] = mapped_column(Date)
    availability: Mapped[str] = mapped_column(String(16), default="available", index=True)
    amenities: Mapped[list[str]] = jlist()
    connectivity: Mapped[list[str]] = jlist()
    landmarks: Mapped[list[str]] = jlist()
    lifestyle: Mapped[list[str]] = jlist()
    investment: Mapped[dict[str, Any]] = jdict()
    buyer_profiles: Mapped[list[str]] = jlist()
    description: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[list[str]] = jlist()
    usps: Mapped[list[str]] = jlist()
    advantages: Mapped[list[str]] = jlist()
    disadvantages: Mapped[list[str]] = jlist()
    talking_points: Mapped[list[str]] = jlist()
    tags: Mapped[list[str]] = jlist()
    # release 3 inventory fields
    state: Mapped[str | None] = mapped_column(String(80))
    subtype: Mapped[str | None] = mapped_column(String(60))
    price_min: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    price_max: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    # INR equivalent at the fixed rates in app/money.py, for cross-market search and analytics
    price_inr: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), index=True)
    has_lift: Mapped[bool | None] = mapped_column(Boolean)
    maintenance: Mapped[dict[str, Any]] = jdict()
    legal_status: Mapped[str | None] = mapped_column(String(200))
    rental_potential: Mapped[str | None] = mapped_column(String(24))
    investment_suitability: Mapped[str | None] = mapped_column(String(16))
    neighbourhood_character: Mapped[str | None] = mapped_column(String(16))
    # nearest place per category: [{category, name, place_id, distance_km, synthetic}]
    nearby_facilities: Mapped[list[Any]] = jlist()
    data_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_source: Mapped[str] = mapped_column(String(16), default="demo", index=True)
    demo_status: Mapped[str | None] = mapped_column(String(80))
    import_batch_id: Mapped[uuid.UUID | None] = fk("import_batches.id")
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()
    project: Mapped[Project | None] = relationship(lazy="joined")
    developer: Mapped[Developer | None] = relationship(lazy="joined")


class NearbyPlace(Base):
    """A facility near properties (hospital, school, station...). The demo set is synthetic:
    invented names at invented positions, marked in data_source and demo_status. A PostGIS
    geography column and GiST index (migration 0005) serve radius and nearest searches."""

    __tablename__ = "nearby_places"
    __table_args__ = (Index("ix_nearby_places_city_category", "city", "category"),)
    id: Mapped[uuid.UUID] = pk()
    place_code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(32), index=True)
    address: Mapped[str | None] = mapped_column(String(300))
    locality: Mapped[str | None] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(80))
    country: Mapped[str] = mapped_column(String(64))
    latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal] = mapped_column(Numeric(10, 7))
    data_source: Mapped[str] = mapped_column(String(16), default="demo", index=True)
    demo_status: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = created_col()


class PropertyMedia(Base):
    __tablename__ = "property_media"
    id: Mapped[uuid.UUID] = pk()
    property_id: Mapped[uuid.UUID] = fk("properties.id", nullable=False, ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(16), default="illustration")
    ref: Mapped[str] = mapped_column(String(500))
    caption: Mapped[str | None] = mapped_column(String(200))
    sort: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- imports


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[uuid.UUID] = pk()
    filenames: Mapped[list[str]] = jlist()
    uploaded_by: Mapped[uuid.UUID | None] = fk("team_members.id")
    status: Mapped[str] = mapped_column(String(16), default="previewed", index=True)
    data_source: Mapped[str] = mapped_column(String(16), default="client")
    mapping: Mapped[dict[str, Any]] = jdict()
    total: Mapped[int] = mapped_column(Integer, default=0)
    valid: Mapped[int] = mapped_column(Integer, default=0)
    invalid: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    new: Mapped[int] = mapped_column(Integer, default=0)
    updates: Mapped[int] = mapped_column(Integer, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()


class ImportRow(Base):
    __tablename__ = "import_rows"
    id: Mapped[uuid.UUID] = pk()
    batch_id: Mapped[uuid.UUID] = fk("import_batches.id", nullable=False, ondelete="CASCADE")
    file_name: Mapped[str] = mapped_column(String(200))
    row_number: Mapped[int] = mapped_column(Integer)
    property_code: Mapped[str | None] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(16))  # create update unchanged invalid duplicate
    status: Mapped[str] = mapped_column(
        String(16), default="pending"
    )  # pending done failed skipped
    errors: Mapped[list[str]] = jlist()
    changes: Mapped[list[str]] = jlist()
    data: Mapped[dict[str, Any]] = jdict()
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")


# ---------------------------------------------------------------- CRM


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[uuid.UUID] = pk()
    full_name: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(254))
    source: Mapped[str] = mapped_column(String(24), default="web_call")
    status: Mapped[str] = mapped_column(String(32), default="new", index=True)
    temperature: Mapped[str] = mapped_column(String(8), default="cold", index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    score_factors: Mapped[list[dict[str, Any]]] = jlist()
    assigned_to: Mapped[uuid.UUID | None] = fk("team_members.id")
    next_action: Mapped[str | None] = mapped_column(String(300))
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[str] = mapped_column(String(16), default="client", index=True)
    last_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Cross-call identity: when this record was matched to a returning buyer, and how.
    identity_method: Mapped[str | None] = mapped_column(String(24))
    language: Mapped[str | None] = mapped_column(String(12))  # the buyer's last spoken language
    identity_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A record started on a call and later recognised as an existing buyer points here. It is
    # kept (never deleted) for the audit trail and hidden from the lead list.
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        ID, ForeignKey("leads.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()
    preferences: Mapped[BuyerPreferences | None] = relationship(
        lazy="joined", uselist=False, cascade="all, delete-orphan"
    )
    agent: Mapped[TeamMember | None] = relationship(lazy="joined")


class BuyerPreferences(Base):
    __tablename__ = "buyer_preferences"
    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True
    )
    countries: Mapped[list[str]] = jlist()
    cities: Mapped[list[str]] = jlist()
    localities: Mapped[list[str]] = jlist()
    property_types: Mapped[list[str]] = jlist()
    listing_type: Mapped[str | None] = mapped_column(String(8))
    bedrooms_min: Mapped[int | None] = mapped_column(Integer)
    bedrooms_max: Mapped[int | None] = mapped_column(Integer)
    area_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    area_unit: Mapped[str | None] = mapped_column(String(8))
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    budget_currency: Mapped[str | None] = mapped_column(String(3))
    budget_type: Mapped[str | None] = mapped_column(String(12))
    stretch_pct: Mapped[int | None] = mapped_column(Integer)
    # budget shape (release 3): range floor, down payment, what the budget covers, segment
    budget_min: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    down_payment_pct: Mapped[int | None] = mapped_column(Integer)
    down_payment_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    budget_includes_charges: Mapped[bool | None] = mapped_column(Boolean)
    budget_segment: Mapped[str | None] = mapped_column(String(16))  # affordable | luxury
    purpose: Mapped[str | None] = mapped_column(String(24))
    timeline_months: Mapped[int | None] = mapped_column(Integer)
    timeline_text: Mapped[str | None] = mapped_column(String(120))
    financing: Mapped[str | None] = mapped_column(String(24))
    decision_makers: Mapped[str | None] = mapped_column(String(200))
    decision_makers_involved: Mapped[bool | None] = mapped_column(Boolean)
    amenities: Mapped[list[str]] = jlist()
    lifestyle: Mapped[list[str]] = jlist()
    family_size: Mapped[int | None] = mapped_column(Integer)
    readiness: Mapped[str | None] = mapped_column(String(24))
    site_visit_interest: Mapped[bool | None] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = updated_col()


class LeadEvent(Base):
    __tablename__ = "lead_events"
    id: Mapped[uuid.UUID] = pk()
    lead_id: Mapped[uuid.UUID] = fk("leads.id", nullable=False, ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(24), index=True)
    category: Mapped[str | None] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text, default="")
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")
    call_id: Mapped[uuid.UUID | None] = fk("calls.id")
    actor: Mapped[str] = mapped_column(String(80), default="system")
    created_at: Mapped[datetime] = created_col()


class LeadProperty(Base):
    __tablename__ = "lead_properties"
    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), primary_key=True
    )
    relation: Mapped[str] = mapped_column(String(16), primary_key=True)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_col()
    property: Mapped[Property] = relationship(lazy="joined")


class FollowUp(Base):
    __tablename__ = "follow_ups"
    id: Mapped[uuid.UUID] = pk()
    lead_id: Mapped[uuid.UUID] = fk("leads.id", nullable=False, ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    preferred_time: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(Text)
    assigned_to: Mapped[uuid.UUID | None] = fk("team_members.id")
    created_by: Mapped[str] = mapped_column(String(80), default="ai")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- calls


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[uuid.UUID] = pk()
    vapi_call_id: Mapped[str] = mapped_column(String(120), unique=True)
    lead_id: Mapped[uuid.UUID | None] = fk("leads.id", ondelete="SET NULL")
    channel: Mapped[str] = mapped_column(String(16), default="web")  # web phone simulated
    status: Mapped[str] = mapped_column(String(16), default="in_progress", index=True)
    caller_number: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime] = created_col()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    ended_reason: Mapped[str | None] = mapped_column(String(80))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    transcript: Mapped[str | None] = mapped_column(Text)
    sim_state: Mapped[dict[str, Any]] = jdict()
    # Conversation engine state (app/engine/context.py): language, presented properties, what
    # was asked, decisions, and the post-call audit of unsupported claims.
    state: Mapped[dict[str, Any]] = jdict()
    # The Vapi account whose secret this call first used; it keeps that account's
    # configuration until it ends, even if another account becomes active meanwhile.
    vapi_account: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[str | None] = mapped_column(String(12))
    client_ip: Mapped[str | None] = mapped_column(String(64))
    data_source: Mapped[str] = mapped_column(String(16), default="client", index=True)
    lead: Mapped[Lead | None] = relationship(lazy="joined")


class CallSummary(Base):
    __tablename__ = "call_summaries"
    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calls.id", ondelete="CASCADE"), primary_key=True
    )
    summary: Mapped[str] = mapped_column(Text, default="")
    structured: Mapped[dict[str, Any]] = jdict()
    source: Mapped[str] = mapped_column(String(24), default="backend")
    created_at: Mapped[datetime] = created_col()


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (UniqueConstraint("vapi_call_id", "tool_call_id"),)
    id: Mapped[uuid.UUID] = pk()
    vapi_call_id: Mapped[str] = mapped_column(String(120), index=True)
    tool_call_id: Mapped[str] = mapped_column(String(200))
    tool_name: Mapped[str] = mapped_column(String(64), index=True)
    arguments: Mapped[dict[str, Any]] = jdict()
    result: Mapped[dict[str, Any]] = jdict()
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- site visits


class VisitSlot(Base):
    __tablename__ = "visit_slots"
    __table_args__ = (UniqueConstraint("project_id", "starts_at"),)
    id: Mapped[uuid.UUID] = pk()
    project_id: Mapped[uuid.UUID] = fk("projects.id", nullable=False, ondelete="CASCADE")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int] = mapped_column(Integer, default=2)
    booked: Mapped[int] = mapped_column(Integer, default=0)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class SiteVisit(Base):
    __tablename__ = "site_visits"
    id: Mapped[uuid.UUID] = pk()
    lead_id: Mapped[uuid.UUID] = fk("leads.id", nullable=False, ondelete="CASCADE")
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    slot_id: Mapped[uuid.UUID | None] = fk("visit_slots.id")
    # Empty while a visit is only offered or accepted on the call.
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    assigned_to: Mapped[uuid.UUID | None] = fk("team_members.id")
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80), default="ai")
    # A booking made in demo mode: never a real appointment, and labelled so everywhere.
    demo_booking: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    data_source: Mapped[str] = mapped_column(String(16), default="client", index=True)
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()
    lead: Mapped[Lead] = relationship(lazy="joined")
    property: Mapped[Property | None] = relationship(lazy="joined")
    agent: Mapped[TeamMember | None] = relationship(lazy="joined")


# ---------------------------------------------------------------- system


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = updated_col()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = pk()
    actor_id: Mapped[uuid.UUID | None] = fk("team_members.id")
    actor_label: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = jdict()
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_col()


class VapiTool(Base):
    __tablename__ = "vapi_tools"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    vapi_tool_id: Mapped[str | None] = mapped_column(String(80))
    definition_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="not_synced")
    attached: Mapped[bool] = mapped_column(Boolean, default=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verify_detail: Mapped[list[str]] = jlist()
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    live_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- buyer memory


class BuyerRequirement(Base):
    """One thing the buyer needs, with how much it matters and where it came from. A change
    never overwrites: the old row is marked superseded and points at its replacement."""

    __tablename__ = "buyer_requirements"
    __table_args__ = (Index("ix_buyer_requirements_active", "lead_id", "key", "status"),)
    id: Mapped[uuid.UUID] = pk()
    lead_id: Mapped[uuid.UUID] = fk("leads.id", nullable=False, ondelete="CASCADE")
    key: Mapped[str] = mapped_column(String(40))
    value: Mapped[Any] = mapped_column(JSONB)
    label: Mapped[str] = mapped_column(String(300), default="")
    priority: Mapped[str] = mapped_column(String(16), default="strong")
    source: Mapped[str] = mapped_column(String(16), default="explicit")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    note: Mapped[str | None] = mapped_column(String(500))
    call_id: Mapped[uuid.UUID | None] = fk("calls.id")
    actor: Mapped[str] = mapped_column(String(80), default="ai")
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(ID)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- knowledge


class KnowledgeDocument(Base):
    """A source of company or project facts. Only verified documents are used as evidence."""

    __tablename__ = "knowledge_documents"
    id: Mapped[uuid.UUID] = pk()
    title: Mapped[str] = mapped_column(String(200))
    doc_type: Mapped[str] = mapped_column(String(24), default="other", index=True)
    category: Mapped[str | None] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(300), default="upload")
    file_name: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    city: Mapped[str | None] = mapped_column(String(80))
    locality: Mapped[str | None] = mapped_column(String(120))
    review_by: Mapped[date | None] = mapped_column(Date)
    uploaded_by: Mapped[uuid.UUID | None] = fk("team_members.id")
    verified_by: Mapped[uuid.UUID | None] = fk("team_members.id")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_note: Mapped[str | None] = mapped_column(Text)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    # The extracted text, page by page ([[page, text], ...]), so re-indexing is exact.
    pages: Mapped[list[Any]] = jlist()
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[uuid.UUID] = pk()
    document_id: Mapped[uuid.UUID] = fk(
        "knowledge_documents.id", nullable=False, ondelete="CASCADE"
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    terms: Mapped[dict[str, Any]] = jdict()  # term -> count, for BM25
    length: Mapped[int] = mapped_column(Integer, default=0)
    # The chunk's embedding as JSON, used when pgvector is not installed (the `embedding`
    # vector column, added by migration 0006 when it is, is not mapped here).
    embedding_json: Mapped[list[float] | None] = mapped_column(JSONB)


class KnowledgeVerification(Base):
    """Every review decision on a document, so the verification history is visible."""

    __tablename__ = "knowledge_verifications"
    id: Mapped[uuid.UUID] = pk()
    document_id: Mapped[uuid.UUID] = fk(
        "knowledge_documents.id", nullable=False, ondelete="CASCADE"
    )
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = fk("team_members.id")
    actor_label: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- handoff and notifications


class TransferEvent(Base):
    __tablename__ = "transfer_events"
    id: Mapped[uuid.UUID] = pk()
    call_id: Mapped[uuid.UUID | None] = fk("calls.id")
    lead_id: Mapped[uuid.UUID | None] = fk("leads.id")
    reason: Mapped[str] = mapped_column(String(500))
    category: Mapped[str | None] = mapped_column(String(32))
    # requested -> forwarding (Vapi began the transfer) -> transferred | failed; or callback
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    destination: Mapped[str | None] = mapped_column(String(64))
    context: Mapped[dict[str, Any]] = jdict()
    follow_up_id: Mapped[uuid.UUID | None] = fk("follow_ups.id")
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()


class Notification(Base):
    """Something the team should see (visit requested, handoff, unanswered question)."""

    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = pk()
    kind: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    lead_id: Mapped[uuid.UUID | None] = fk("leads.id")
    assigned_to: Mapped[uuid.UUID | None] = fk("team_members.id")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered: Mapped[str | None] = mapped_column(String(32))  # webhook delivery result
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- integrations


class IntegrationConfig(Base):
    """Server-side connection settings managed from the dashboard. Secrets are encrypted at
    rest (app/secretbox.py) and never returned to the browser."""

    __tablename__ = "integration_configs"
    name: Mapped[str] = mapped_column(String(32), primary_key=True)  # "vapi", "vapi-2b7c..."
    kind: Mapped[str] = mapped_column(String(16), default="vapi", server_default="vapi", index=True)
    label: Mapped[str | None] = mapped_column(String(80))  # what the admin calls this account
    public_key_enc: Mapped[str | None] = mapped_column(Text)
    public_key_hint: Mapped[str | None] = mapped_column(String(16))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    api_key_enc: Mapped[str | None] = mapped_column(Text)
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text)
    key_hint: Mapped[str | None] = mapped_column(String(16))  # last 4 characters only
    assistant_id: Mapped[str | None] = mapped_column(String(80))
    assistant_name: Mapped[str | None] = mapped_column(String(200))
    credential_id: Mapped[str | None] = mapped_column(String(80))
    public_base_url: Mapped[str | None] = mapped_column(String(300))
    options: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(String(24), default="not_connected")
    last_error: Mapped[str | None] = mapped_column(Text)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = updated_col()


class IntegrationRun(Base):
    """History of every connect, sync, verify, test and assistant update."""

    __tablename__ = "integration_runs"
    id: Mapped[uuid.UUID] = pk()
    integration: Mapped[str] = mapped_column(String(32), default="vapi", index=True)
    action: Mapped[str] = mapped_column(String(32))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    actor: Mapped[str] = mapped_column(String(120))
    summary: Mapped[dict[str, Any]] = jdict()
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = created_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- scenarios (decision engine)


class Scenario(Base):
    """One executable real-estate scenario: a situation, what the engine must decide, and the
    automated test that proves it. Generated scenarios and staff-edited ones share this table;
    every edit makes a new version (scenario_versions)."""

    __tablename__ = "scenarios"
    __table_args__ = (Index("ix_scenarios_category_active", "category", "active"),)
    id: Mapped[uuid.UUID] = pk()
    code: Mapped[str] = mapped_column(String(32), unique=True)
    category: Mapped[str] = mapped_column(String(40))
    subcategory: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(200))
    utterance: Mapped[str] = mapped_column(Text)
    alternatives: Mapped[list[str]] = jlist()
    intent: Mapped[str] = mapped_column(String(40), index=True)
    context: Mapped[dict[str, Any]] = jdict()  # context requirements + preconditions (state)
    conditions: Mapped[list[Any]] = jlist()  # decision conditions
    branches: Mapped[list[Any]] = jlist()
    required_data: Mapped[list[str]] = jlist()
    tools: Mapped[list[str]] = jlist()
    expected: Mapped[dict[str, Any]] = jdict()  # outcome, checks
    evidence: Mapped[list[str]] = jlist()
    crm_updates: Mapped[list[str]] = jlist()
    memory_updates: Mapped[list[str]] = jlist()
    fallback: Mapped[str] = mapped_column(Text, default="")
    test: Mapped[dict[str, Any]] = jdict()  # how the automated test runs it
    signature: Mapped[str] = mapped_column(String(64), index=True)  # meaning, not wording
    version: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="generated")
    last_result: Mapped[str | None] = mapped_column(String(8))  # pass | fail | error
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = updated_col()


class ScenarioVersion(Base):
    __tablename__ = "scenario_versions"
    id: Mapped[uuid.UUID] = pk()
    scenario_id: Mapped[uuid.UUID] = fk("scenarios.id", nullable=False, ondelete="CASCADE")
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any]] = jdict()
    changed_by: Mapped[str] = mapped_column(String(120))
    changed_at: Mapped[datetime] = created_col()


class ScenarioRun(Base):
    __tablename__ = "scenario_runs"
    id: Mapped[uuid.UUID] = pk()
    actor: Mapped[str] = mapped_column(String(120))
    scope: Mapped[dict[str, Any]] = jdict()
    total: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    errored: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict[str, Any]] = jdict()
    started_at: Mapped[datetime] = created_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScenarioResult(Base):
    """Execution log: one row per scenario per run."""

    __tablename__ = "scenario_results"
    id: Mapped[uuid.UUID] = pk()
    run_id: Mapped[uuid.UUID] = fk("scenario_runs.id", nullable=False, ondelete="CASCADE")
    scenario_id: Mapped[uuid.UUID] = fk("scenarios.id", nullable=False, ondelete="CASCADE")
    result: Mapped[str] = mapped_column(String(8))
    detail: Mapped[dict[str, Any]] = jdict()
    ms: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- RAG


class RagModel(Base):
    """The embedding model used for vector retrieval. The default is trained on the verified
    knowledge corpus itself (TF-IDF + truncated SVD, 'LSA'); no external model is downloaded.
    The vectors live in knowledge_chunks.embedding (pgvector, migration 0006)."""

    __tablename__ = "rag_models"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(60))
    dims: Mapped[int] = mapped_column(Integer)
    vocabulary: Mapped[dict[str, Any]] = jdict()  # term -> [index, idf]
    components: Mapped[bytes] = mapped_column(LargeBinary)  # float32 matrix, terms x dims
    chunks: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created_col()


class EvidenceRecord(Base):
    """What a retrieval answered with: question, passages cited, confidence, and whether the
    answer was given or withheld (fail-closed)."""

    __tablename__ = "evidence_records"
    id: Mapped[uuid.UUID] = pk()
    vapi_call_id: Mapped[str | None] = mapped_column(String(80), index=True)
    question: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(String(16))  # answered | withheld | conflict
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    passages: Mapped[list[Any]] = jlist()
    problems: Mapped[list[str]] = jlist()
    created_at: Mapped[datetime] = created_col()


# ---------------------------------------------------------------- lead scoring


class LeadScore(Base):
    """Every score a lead received, with the evidence per factor and the model version."""

    __tablename__ = "lead_scores"
    id: Mapped[uuid.UUID] = pk()
    lead_id: Mapped[uuid.UUID] = fk("leads.id", nullable=False, ondelete="CASCADE")
    score: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(8))
    factors: Mapped[list[Any]] = jlist()
    model_version: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = created_col()
