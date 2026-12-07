from sqlalchemy import Column, Integer, String, Float, DateTime, Enum, ForeignKey, Boolean, JSON, Text, BigInteger, MetaData, SmallInteger
from geoalchemy2 import Geometry
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func
import enum
from config import settings

Base = declarative_base(metadata=MetaData(schema=settings.DATABASE_SCHEMA))

class UserRole(str, enum.Enum):
    SME = "sme"
    RECYCLER = "recycler"
    ADMIN = "admin"

class WasteType(str, enum.Enum):
    PLASTIC = "plastic"
    CARDBOARD = "cardboard"
    GLASS = "glass"
    METAL = "metal"
    ORGANIC = "organic"

class RequestStatus(str, enum.Enum):
    PENDING = "pending"
    CLUSTERED = "clustered"
    ASSIGNED = "assigned"
    COLLECTED = "collected"
    VERIFIED = "verified"

class ZoneStatus(str, enum.Enum):
    OPEN = "open"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    company_name = Column(String)
    role = Column(Enum(UserRole), default=UserRole.SME)
    is_active = Column(Boolean, default=True)
    token_version = Column(Integer, default=0, server_default="0", nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=True, unique=True)
    # Only meaningful for recyclers: an administrator confirms them before they
    # can see other businesses' pickup data.
    is_approved = Column(Boolean, default=False, server_default="false", nullable=False)
    # When the user accepted the privacy policy (site or Telegram registration).
    consent_at = Column(DateTime(timezone=True), nullable=True)
    rating_avg = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class PilotApplication(Base):
    """Guest pilot enquiries, separate from operational waste requests."""
    __tablename__ = "pilot_applications"
    id = Column(Integer, primary_key=True)
    company_name = Column(String(120), nullable=False)
    contact = Column(String(160), nullable=False)
    comment = Column(String(2000), nullable=False, default="")
    language = Column(String(2), nullable=False, default="ru")
    consent_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class RoutingRun(Base):
    """One routing-model call during zone generation, for the research statistics.

    Aggregates only: no coordinates, addresses or company data. B1 and B0 are
    computed on the same instance and never influence the plan.
    """
    __tablename__ = "routing_runs"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    trigger = Column(String(20), nullable=False, default="generate_zones")
    outcome = Column(String(10), nullable=False)  # model | fallback
    fallback_reason = Column(String(40), nullable=True)
    scenario_id = Column(String(64), nullable=True)
    method = Column(String(8), nullable=False, default="P")
    methodology_version = Column(String(20), nullable=True)
    epsilon = Column(String(20), nullable=True)
    config_hash = Column(String(64), nullable=True)
    vendor_manifest_sha256 = Column(String(64), nullable=True)
    status = Column(String(32), nullable=True)
    termination = Column(String(32), nullable=True)
    runtime_ms = Column(Integer, nullable=True)
    construction_ms = Column(Integer, nullable=True)
    local_search_ms = Column(Integer, nullable=True)
    n_requests = Column(Integer, nullable=False)
    n_vehicles = Column(Integer, nullable=True)
    n_routes = Column(Integer, nullable=True)
    capacity_kg = Column(Float, nullable=True)
    total_weight_kg = Column(Float, nullable=False)
    distance_m = Column(Integer, nullable=True)
    duration_s = Column(Integer, nullable=True)
    b1_distance_m = Column(Integer, nullable=True)
    b1_duration_s = Column(Integer, nullable=True)
    b0_distance_m = Column(Integer, nullable=True)
    b0_duration_s = Column(Integer, nullable=True)
    distance_model = Column(String(64), nullable=True)
    detour_factor = Column(Float, nullable=True)
    max_stops = Column(Integer, nullable=True)
    timeout_s = Column(Float, nullable=True)
    zone_ids = Column(JSON, nullable=False, default=list)


class WasteRequest(Base):
    __tablename__ = "waste_requests"
    id = Column(Integer, primary_key=True)
    sme_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    waste_type = Column(Enum(WasteType), nullable=False)
    weight_kg = Column(Float, nullable=False)  # declared by the business
    actual_weight_kg = Column(Float, nullable=True)  # weighed by the recycler at pickup
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    address = Column(String(300), nullable=True)
    pickup_note = Column(String(500), nullable=True)
    # Optional pickup window, minutes after local midnight; NULL means the default 09:00-18:00.
    pickup_from_min = Column(SmallInteger, nullable=True)
    pickup_to_min = Column(SmallInteger, nullable=True)
    location_geom = Column(Geometry('POINT', srid=4326), nullable=False)
    status = Column(Enum(RequestStatus), default=RequestStatus.PENDING, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # When each step happened, for the pilot metrics (time to pickup and so on).
    clustered_at = Column(DateTime(timezone=True), nullable=True)
    assigned_at = Column(DateTime(timezone=True), nullable=True)
    collected_at = Column(DateTime(timezone=True), nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)

class CollectionZone(Base):
    __tablename__ = "collection_zones"
    id = Column(Integer, primary_key=True)
    centroid_lat = Column(Float, nullable=False)
    centroid_lon = Column(Float, nullable=False)
    radius_km = Column(Float)
    total_weight_kg = Column(Float, default=0.0)
    request_ids = Column(JSON)
    recycler_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    status = Column(Enum(ZoneStatus), default=ZoneStatus.OPEN, index=True)
    optimized_route = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    assigned_at = Column(DateTime(timezone=True), nullable=True)

class CollectionEvent(Base):
    __tablename__ = "collection_events"
    id = Column(Integer, primary_key=True)
    zone_id = Column(Integer, ForeignKey("collection_zones.id"))
    recycler_id = Column(Integer, ForeignKey("users.id"))
    start_time = Column(DateTime(timezone=True))
    end_time = Column(DateTime(timezone=True), nullable=True)
    co2_saved_kg = Column(Float, default=0.0)
    actual_weight_kg = Column(Float, nullable=True)

# ========== НОВЫЕ МОДЕЛИ ==========

class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True, index=True)
    from_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    to_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False, server_default='false')
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    from_user = relationship("User", foreign_keys=[from_user_id])
    to_user = relationship("User", foreign_keys=[to_user_id])

class MarketplaceListing(Base):
    __tablename__ = "marketplace_listings"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    waste_type = Column(Enum(WasteType), nullable=False)
    price_per_kg = Column(Float, nullable=False)
    min_kg = Column(Float, default=0)
    max_kg = Column(Float, nullable=True)
    available_kg = Column(Float, nullable=True)
    description = Column(Text, nullable=True)
    location_lat = Column(Float, nullable=True)
    location_lon = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True)
    views = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    
    user = relationship("User", foreign_keys=[user_id])

class MarketplaceOrder(Base):
    __tablename__ = "marketplace_orders"
    id = Column(Integer, primary_key=True)
    listing_id = Column(Integer, ForeignKey("marketplace_listings.id"), nullable=False)
    buyer_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    quantity_kg = Column(Float, nullable=False)
    total_price = Column(Float, nullable=False)
    status = Column(Enum("pending", "accepted", "completed", "cancelled", name="order_status"), default="pending")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    listing = relationship("MarketplaceListing")
    buyer = relationship("User", foreign_keys=[buyer_id])
    seller = relationship("User", foreign_keys=[seller_id])
