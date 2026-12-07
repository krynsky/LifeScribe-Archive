"""Offline geographic resolution: Natural Earth 1:50m country polygons + GeoNames cities500 spatial index.

Data stays 100% local with zero network calls. Boundaries and nearest-city lookups are
approximate and cannot establish personal presence or resolve border disputes.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

COUNTRIES_GEOJSON = Path(__file__).resolve().parent / "data" / "countries.geojson"
GEO_RESOLUTION_NOTE = (
    "Offline Natural Earth v5.1.2 1:50m polygons + GeoNames cities500 nearest-city lookup; "
    "approximate coasts/borders."
)


@dataclass(frozen=True)
class GeoResolution:
    country: str | None
    region: str | None
    city: str | None
    place_label: str | None
    distance_km: float | None = None
    resolution_note: str = GEO_RESOLUTION_NOTE


def _in_ring(x: float, y: float, ring: list[list[float]]) -> bool:
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous[0], previous[1]
        x2, y2 = current[0], current[1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


@lru_cache(maxsize=1)
def _country_polygons() -> list[tuple[float, float, float, float, list[Any], str]]:
    if not COUNTRIES_GEOJSON.is_file():
        return []
    data = json.loads(COUNTRIES_GEOJSON.read_text(encoding="utf-8"))
    polygons: list[tuple[float, float, float, float, list[Any], str]] = []
    for feature in data.get("features", []):
        geometry = feature.get("geometry") or {}
        gtype = geometry.get("type")
        coords = geometry.get("coordinates")
        if not coords:
            continue
        parts = coords if gtype == "MultiPolygon" else [coords]
        name = (feature.get("properties") or {}).get("NAME_EN") or (feature.get("properties") or {}).get("ADMIN")
        if not name:
            continue
        for rings in parts:
            xs = [p[0] for p in rings[0]]
            ys = [p[1] for p in rings[0]]
            polygons.append((min(xs), min(ys), max(xs), max(ys), rings, str(name)))
    return polygons


def country_for_coordinates(latitude: float, longitude: float) -> str | None:
    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90.0 <= latitude <= 90.0
        and -180.0 <= longitude <= 180.0
    ):
        return None
    for left, bottom, right, top, rings, name in _country_polygons():
        if (
            left <= longitude <= right
            and bottom <= latitude <= top
            and _in_ring(longitude, latitude, rings[0])
            and not any(_in_ring(longitude, latitude, hole) for hole in rings[1:])
        ):
            return name
    return None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


@lru_cache(maxsize=1)
def _city_spatial_index() -> tuple[
    dict[tuple[int, int], list[tuple[float, float, str, str, str, int]]],
    dict[str, str],
    dict[str, str],
]:
    """Build a lightweight 1x1 degree spatial grid over GeoNames cities500."""
    try:
        import geonamescache  # type: ignore[import-untyped]
    except ImportError:
        return {}, {}, {}

    gc = geonamescache.GeonamesCache(min_city_population=500)
    countries_map = {code: info.get("name", code) for code, info in gc.get_countries().items()}
    us_states = {code: info.get("name", code) for code, info in gc.get_us_states().items()}

    grid: dict[tuple[int, int], list[tuple[float, float, str, str, str, int]]] = {}
    for city in gc.get_cities().values():
        lat = float(city["latitude"])
        lon = float(city["longitude"])
        name = str(city["name"])
        cc = str(city.get("countrycode", ""))
        admin1 = str(city.get("admin1code", ""))
        pop = int(city.get("population") or 0)
        key = (int(math.floor(lat)), int(math.floor(lon)))
        grid.setdefault(key, []).append((lat, lon, name, cc, admin1, pop))
    return grid, countries_map, us_states


def resolve_coordinates(
    latitude: float,
    longitude: float,
    max_city_distance_km: float = 80.0,
) -> GeoResolution:
    """Resolve latitude/longitude to offline country, region, and nearest city."""
    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90.0 <= latitude <= 90.0
        and -180.0 <= longitude <= 180.0
    ):
        return GeoResolution(country=None, region=None, city=None, place_label=None)

    country = country_for_coordinates(latitude, longitude)
    grid, countries_map, us_states = _city_spatial_index()

    best_city: str | None = None
    best_region: str | None = None
    best_cc: str | None = None
    best_dist: float | None = None

    if grid:
        base_lat = int(math.floor(latitude))
        base_lon = int(math.floor(longitude))
        candidates: list[tuple[float, str, str, str, int]] = []
        for dlat in (-1, 0, 1):
            for dlon in (-1, 0, 1):
                lon_cell = base_lon + dlon
                if lon_cell < -180:
                    lon_cell += 360
                elif lon_cell >= 180:
                    lon_cell -= 360
                bucket = grid.get((base_lat + dlat, lon_cell))
                if not bucket:
                    continue
                for clat, clon, cname, cc, admin1, pop in bucket:
                    dist = _haversine_km(latitude, longitude, clat, clon)
                    if dist <= max_city_distance_km:
                        candidates.append((dist, cname, cc, admin1, pop))
        if candidates:
            # Prefer nearest city; if multiple are within 8km, prefer larger population center slightly.
            candidates.sort(key=lambda c: (round(c[0], 1), -c[4]))
            best_dist, best_city, best_cc, admin1, _ = candidates[0]
            if best_cc == "US" and admin1 in us_states:
                best_region = us_states[admin1]
            elif admin1:
                best_region = admin1
            if not country and best_cc:
                country = countries_map.get(best_cc, best_cc)

    parts = [p for p in (best_city, best_region if best_cc == "US" else None, country) if p]
    place_label = ", ".join(parts) if parts else None
    return GeoResolution(
        country=country,
        region=best_region,
        city=best_city,
        place_label=place_label,
        distance_km=round(best_dist, 2) if best_dist is not None else None,
        resolution_note=GEO_RESOLUTION_NOTE,
    )
