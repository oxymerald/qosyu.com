from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from auth import validate_password_strength
from models import RequestStatus, UserRole, WasteType, ZoneStatus


# ========== Пользователи и авторизация ==========

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    company_name: str = Field(..., min_length=2, max_length=120)
    # Роль admin намеренно недоступна при самостоятельной регистрации
    role: Literal[UserRole.SME, UserRole.RECYCLER] = UserRole.SME
    # Согласие на обработку персональных данных (политика конфиденциальности).
    consent: Literal[True]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("company_name")
    @classmethod
    def strip_company(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Название компании слишком короткое")
        return v

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        error = validate_password_strength(v)
        if error:
            raise ValueError(error)
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v: str) -> str:
        error = validate_password_strength(v)
        if error:
            raise ValueError(error)
        return v


class UserOut(BaseModel):
    id: int
    email: str
    company_name: Optional[str] = None
    role: UserRole
    is_approved: bool = False
    rating_avg: float = 0.0
    # Скрытое исходное поле — наружу отдаём только производный флаг ниже
    telegram_chat_id: Optional[int] = Field(default=None, exclude=True)

    @computed_field
    @property
    def telegram_linked(self) -> bool:
        return self.telegram_chat_id is not None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# ========== Заявки ==========

# Pickup windows are local times of one collection day. Requests without a
# window are planned with the default; the routing model plans 08:00-20:00.
PICKUP_DAY_START_MIN = 8 * 60
PICKUP_DAY_END_MIN = 20 * 60
DEFAULT_PICKUP_WINDOW_MIN = (9 * 60, 18 * 60)
MIN_PICKUP_WINDOW_MIN = 60
_CLOCK_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


def clock_to_minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def minutes_to_clock(value: Optional[int]) -> Optional[str]:
    return None if value is None else f"{value // 60:02d}:{value % 60:02d}"


class WasteRequestCreate(BaseModel):
    waste_type: WasteType
    weight_kg: float = Field(..., gt=0, le=50_000)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    address: Optional[str] = Field(None, max_length=300)
    pickup_note: Optional[str] = Field(None, max_length=500)
    pickup_from: Optional[str] = Field(None, pattern=_CLOCK_PATTERN, description="HH:MM, local time")
    pickup_to: Optional[str] = Field(None, pattern=_CLOCK_PATTERN, description="HH:MM, local time")

    @field_validator("address", "pickup_note")
    @classmethod
    def clean_pickup_text(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def check_pickup_window(self):
        if (self.pickup_from is None) != (self.pickup_to is None):
            raise ValueError("Укажите начало и конец окна приёма")
        if self.pickup_from is not None:
            start, end = clock_to_minutes(self.pickup_from), clock_to_minutes(self.pickup_to)
            if start < PICKUP_DAY_START_MIN or end > PICKUP_DAY_END_MIN:
                raise ValueError("Окно приёма должно быть между 08:00 и 20:00")
            if end - start < MIN_PICKUP_WINDOW_MIN:
                raise ValueError("Окно приёма должно быть не короче часа")
        return self

    @property
    def pickup_window_min(self) -> tuple[Optional[int], Optional[int]]:
        if self.pickup_from is None:
            return None, None
        return clock_to_minutes(self.pickup_from), clock_to_minutes(self.pickup_to)


class WasteRequestOut(BaseModel):
    id: int
    sme_id: int
    waste_type: WasteType
    weight_kg: float
    actual_weight_kg: Optional[float] = None
    latitude: float
    longitude: float
    address: Optional[str] = None
    pickup_note: Optional[str] = None
    pickup_from_min: Optional[int] = Field(default=None, exclude=True)
    pickup_to_min: Optional[int] = Field(default=None, exclude=True)
    status: RequestStatus
    created_at: datetime
    assigned_at: Optional[datetime] = None
    collected_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None

    @computed_field
    @property
    def pickup_from(self) -> Optional[str]:
        return minutes_to_clock(self.pickup_from_min)

    @computed_field
    @property
    def pickup_to(self) -> Optional[str]:
        return minutes_to_clock(self.pickup_to_min)

    class Config:
        from_attributes = True


class CollectionZoneOut(BaseModel):
    id: int
    centroid_lat: float
    centroid_lon: float
    radius_km: Optional[float] = None
    total_weight_kg: float
    request_count: int
    status: ZoneStatus
    optimized_route: Optional[dict] = None


# ========== Маркетплейс ==========

class ListingCreate(BaseModel):
    waste_type: WasteType
    price_per_kg: float = Field(..., gt=0, le=1_000_000)
    min_kg: float = Field(0, ge=0, le=50_000)
    max_kg: Optional[float] = Field(None, gt=0, le=50_000)
    available_kg: Optional[float] = Field(None, gt=0, le=1_000_000)
    description: Optional[str] = Field(None, max_length=2000)
    location_lat: Optional[float] = Field(None, ge=-90, le=90)
    location_lon: Optional[float] = Field(None, ge=-180, le=180)
    expires_at: Optional[datetime] = None

    @model_validator(mode="after")
    def check_ranges(self):
        if self.max_kg is not None and self.min_kg > self.max_kg:
            raise ValueError("min_kg не может быть больше max_kg")
        if self.expires_at is not None:
            expires = self.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                raise ValueError("expires_at должен быть в будущем")
        return self


class OrderCreate(BaseModel):
    listing_id: int = Field(..., gt=0)
    quantity_kg: float = Field(..., gt=0, le=1_000_000)


class OrderStatusUpdate(BaseModel):
    status: Literal["accepted", "cancelled", "completed"]


# ========== Зоны (переработчик) ==========

class GenerateZonesIn(BaseModel):
    """Optional fleet override for one run of the routing model."""
    model_config = ConfigDict(extra="forbid")
    vehicles: Optional[int] = Field(None, ge=1, le=10)
    capacity_kg: Optional[float] = Field(None, ge=10, le=20_000)


class ZoneComplete(BaseModel):
    actual_weight_kg: Optional[float] = Field(None, gt=0, le=1_000_000)
    # Weighed mass per request id; requests left out keep their declared weight.
    weights: Optional[dict[int, float]] = None

    @field_validator("weights")
    @classmethod
    def check_weights(cls, value):
        if value is None:
            return None
        if len(value) > 50:
            raise ValueError("Не более 50 точек за раз")
        if any(not (0 < kg <= 50_000) for kg in value.values()):
            raise ValueError("Вес точки должен быть от 0 до 50000 кг")
        return value
