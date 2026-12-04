"""Map helpers. The base map is always OpenStreetMap tiles loaded by the browser;
2GIS is used only for address search here (routes and the matrix live in services)."""
from fastapi import APIRouter, Depends, Query

from config import settings
from dependencies import get_current_user
from security import rate_limit
from services import dgis

router = APIRouter(prefix="/maps", tags=["maps"])


@router.get("/status")
async def status():
    # Base map provider is fixed: no 2GIS Raster Tiles key or quota is involved.
    return {"provider": "osm", "geocoder": bool(settings.DGIS_API_KEY)}


@router.get("/search", dependencies=[Depends(rate_limit("map-search", 30, 60))])
async def search(q: str = Query(min_length=3, max_length=250), _=Depends(get_current_user)):
    return {"provider": "2gis", "items": await dgis.geocode(q.strip())}

