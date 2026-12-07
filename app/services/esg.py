from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, func, select

from models import CollectionZone, WasteRequest, WasteType
from services.collection_access import zone_has_request

# Model parameter, kg CO₂e per kg of cardboard. It is not a measured result.
CARDBOARD_CO2E_PER_KG = 0.315
CO2E_FORMULA_RU = (
    f"Расчётный модельный эквивалент: масса картона × {str(CARDBOARD_CO2E_PER_KG).replace('.', ',')} кг CO₂-экв./кг."
)


def calculate_co2_saved(cardboard_kg: float) -> float:
    equivalent = Decimal(str(cardboard_kg)) * Decimal(str(CARDBOARD_CO2E_PER_KG))
    return float(equivalent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def effective_weight():
    """Weighed mass when the recycler entered it, otherwise the declared mass."""
    return func.coalesce(WasteRequest.actual_weight_kg, WasteRequest.weight_kg)


def collected_weights_query():
    weight = effective_weight()
    cardboard = case((WasteRequest.waste_type == WasteType.CARDBOARD, weight), else_=0)
    return select(func.coalesce(func.sum(weight), 0), func.coalesce(func.sum(cardboard), 0))


async def zone_cardboard_weights(db, zone_ids):
    query = (
        select(CollectionZone.id, func.sum(effective_weight()))
        .join(WasteRequest, zone_has_request())
        .where(CollectionZone.id.in_(zone_ids), WasteRequest.waste_type == WasteType.CARDBOARD)
        .group_by(CollectionZone.id)
    )
    return dict((await db.execute(query)).all())
