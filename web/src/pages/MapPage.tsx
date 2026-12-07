import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { CalendarRange, Globe2, MapPin, RotateCcw } from 'lucide-react';
import { api, buildExplorerUrl, type AnalyticsFilterParams, type MapPin as MapPinData } from '../api/client';
import { AnalyticsFilterBar } from '../components/AnalyticsFilterBar';

export function MapPage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<AnalyticsFilterParams>({});
  const [yearFrom, setYearFrom] = useState<number | null>(null);
  const [yearTo, setYearTo] = useState<number | null>(null);
  const [selectedPin, setSelectedPin] = useState<MapPinData | null>(null);

  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const geoLayerRef = useRef<L.GeoJSON | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);

  const effectiveFilters: AnalyticsFilterParams = {
    ...filters,
    year_from: yearFrom ?? undefined,
    year_to: yearTo ?? undefined,
  };

  const { data: mapData, isLoading } = useQuery({
    queryKey: ['analytics-map', effectiveFilters],
    queryFn: () => api.getAnalyticsMap(effectiveFilters),
  });

  const { data: worldGeo } = useQuery({
    queryKey: ['world-geojson'],
    queryFn: api.getWorldGeoJson,
    staleTime: Infinity,
  });

  const minBound = mapData?.year_bounds.min_year ?? null;
  const maxBound = mapData?.year_bounds.max_year ?? null;
  const sliderMin = minBound ?? 1990;
  const sliderMax = maxBound ?? new Date().getFullYear();
  const activeFrom = yearFrom ?? sliderMin;
  const activeTo = yearTo ?? sliderMax;

  // Initialize Leaflet map once (100% offline vector canvas, zero external tile calls)
  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return;
    const map = L.map(mapContainerRef.current, {
      center: [22, 10],
      zoom: 2,
      minZoom: 1,
      maxZoom: 12,
      worldCopyJump: true,
      attributionControl: false,
    });
    mapRef.current = map;
    markersLayerRef.current = L.layerGroup().addTo(map);

    return () => {
      map.remove();
      mapRef.current = null;
      geoLayerRef.current = null;
      markersLayerRef.current = null;
    };
  }, []);

  // Render offline Natural Earth vector country polygons & highlight visited countries
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !worldGeo) return;

    const visitedSet = new Set((mapData?.countries || []).map((c) => c.country.toLowerCase()));

    if (geoLayerRef.current) {
      geoLayerRef.current.remove();
    }
    const layer = L.geoJSON(worldGeo, {
      style: (feature) => {
        const name = String(feature?.properties?.NAME_EN || feature?.properties?.ADMIN || '').toLowerCase();
        const isVisited = visitedSet.has(name);
        return {
          color: '#b8c4c0',
          weight: 0.75,
          fillColor: isVisited ? '#99ded4' : '#f4f2eb',
          fillOpacity: isVisited ? 0.85 : 0.95,
        };
      },
      onEachFeature: (feature, fLayer) => {
        const name = String(feature?.properties?.NAME_EN || feature?.properties?.ADMIN || '');
        if (name && visitedSet.has(name.toLowerCase())) {
          fLayer.bindTooltip(name, { sticky: true });
        }
      },
    }).addTo(map);
    geoLayerRef.current = layer;
    if (markersLayerRef.current) {
      markersLayerRef.current.eachLayer((m) => {
        if ('bringToFront' in m && typeof (m as L.Path).bringToFront === 'function') {
          (m as L.Path).bringToFront();
        }
      });
    }
  }, [worldGeo, mapData?.countries]);

  // Render clustered proportional markers
  useEffect(() => {
    const map = mapRef.current;
    const group = markersLayerRef.current;
    if (!map || !group) return;
    group.clearLayers();

    const pins = mapData?.pins || [];
    if (pins.length === 0) return;

    const bounds: L.LatLngExpression[] = [];
    pins.forEach((pin) => {
      const radius = Math.min(20, Math.max(6, 5 + Math.log2(pin.point_count + 1) * 3.2));
      const marker = L.circleMarker([pin.latitude, pin.longitude], {
        radius,
        color: '#0f766e',
        weight: 2,
        fillColor: '#14b8a6',
        fillOpacity: 0.75,
      });
      marker.bindTooltip(
        `<strong>${pin.label}</strong><br/>${pin.item_count} item(s) · ${pin.point_count} point(s)`,
        { direction: 'top' },
      );
      marker.on('click', () => {
        setSelectedPin(pin);
      });
      marker.addTo(group);
      bounds.push([pin.latitude, pin.longitude]);
    });

    if (bounds.length === 1) {
      map.setView(bounds[0], 5);
    } else if (bounds.length > 1) {
      map.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 6 });
    }
  }, [mapData?.pins]);

  const focusCoords = (lat: number | null, lon: number | null) => {
    if (lat != null && lon != null && mapRef.current) {
      mapRef.current.setView([lat, lon], 6, { animate: true });
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Travel & Geographic Map</h1>
          <p className="mt-1 text-sm text-stone-600">
            100% offline vector map built from photo/video EXIF GPS, Google Location History exports, and manual places.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="rounded-xl border border-stone-200 bg-white px-3 py-1.5 font-medium text-stone-700">
            <Globe2 className="mr-1.5 inline h-3.5 w-3.5 text-teal-700" />
            <strong>{mapData?.countries_count ?? 0}</strong> countries · <strong>{mapData?.cities_count ?? 0}</strong> cities
          </span>
          <span className="rounded-xl border border-stone-200 bg-white px-3 py-1.5 font-medium text-stone-700">
            <MapPin className="mr-1.5 inline h-3.5 w-3.5 text-sky-600" />
            <strong>{(mapData?.total_points ?? 0).toLocaleString()}</strong> points ({mapData?.geotagged_items ?? 0} items)
          </span>
        </div>
      </div>

      <AnalyticsFilterBar filters={filters} onChange={setFilters} hideYearInputs />

      {/* Year Range Slider */}
      {minBound !== null && maxBound !== null && minBound < maxBound && (
        <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-stone-200 bg-white px-4 py-3 text-xs shadow-2xs">
          <span className="inline-flex items-center gap-1.5 font-semibold text-stone-800">
            <CalendarRange className="h-4 w-4 text-teal-700" />
            Year Range: <span className="font-mono text-teal-800">{activeFrom} – {activeTo}</span>
          </span>
          <div className="flex flex-1 flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-stone-600">
              From
              <input
                type="range"
                min={sliderMin}
                max={sliderMax}
                value={activeFrom}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setYearFrom(v);
                  if (yearTo !== null && v > yearTo) setYearTo(v);
                }}
                className="w-32 accent-teal-700 sm:w-44"
              />
            </label>
            <label className="flex items-center gap-2 text-stone-600">
              To
              <input
                type="range"
                min={sliderMin}
                max={sliderMax}
                value={activeTo}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setYearTo(v);
                  if (yearFrom !== null && v < yearFrom) setYearFrom(v);
                }}
                className="w-32 accent-teal-700 sm:w-44"
              />
            </label>
          </div>
          {(yearFrom !== null || yearTo !== null) && (
            <button
              type="button"
              onClick={() => {
                setYearFrom(null);
                setYearTo(null);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-stone-100 px-2.5 py-1 text-stone-700 hover:bg-stone-200"
            >
              <RotateCcw className="h-3 w-3" /> Reset Years
            </button>
          )}
        </div>
      )}

      {/* Map Canvas + Selected Cluster Inspector */}
      <div className="relative overflow-hidden rounded-2xl border border-stone-200 bg-[#e6eff4] shadow-xs">
        <div ref={mapContainerRef} className="h-[430px] w-full z-0" style={{ background: '#e6eff4' }} />

        {isLoading && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-white/50 text-xs text-stone-600">
            Loading map pins...
          </div>
        )}

        {selectedPin && (
          <div className="absolute bottom-4 left-4 right-4 z-[400] max-w-sm rounded-2xl border border-stone-200 bg-white/95 p-4 text-xs shadow-lg backdrop-blur-xs">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-stone-900">{selectedPin.label}</div>
                <div className="mt-0.5 text-stone-500">
                  {selectedPin.item_count} item(s) · {selectedPin.point_count} coordinate point(s)
                  {selectedPin.min_year && (
                    <> · {selectedPin.min_year === selectedPin.max_year ? selectedPin.min_year : `${selectedPin.min_year}–${selectedPin.max_year}`}</>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedPin(null)}
                className="rounded px-1.5 py-0.5 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
              >
                ✕
              </button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1">
              {selectedPin.sources.map((s) => (
                <span key={s} className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                  {s}
                </span>
              ))}
            </div>
            {selectedPin.sample_titles.length > 0 && (
              <ul className="mt-2 space-y-0.5 text-[11px] text-stone-600">
                {selectedPin.sample_titles.map((t) => (
                  <li key={t} className="truncate">• {t}</li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex justify-end">
              <button
                type="button"
                onClick={() =>
                  navigate(
                    buildExplorerUrl({
                      ...effectiveFilters,
                      country: selectedPin.country || undefined,
                      city: selectedPin.city || undefined,
                    }),
                  )
                }
                className="rounded-lg bg-teal-700 px-3 py-1.5 font-medium text-white hover:bg-teal-800"
              >
                Inspect Items in Explorer →
              </button>
            </div>
          </div>
        )}
      </div>

      <p className="text-[11px] text-stone-500">
        Offline Natural Earth 1:50m boundaries + GeoNames cities500 lookup. Camera GPS and timeline records indicate device location, not verified personal presence.
      </p>

      {/* Country & City Summary Tables */}
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">
            Countries ({mapData?.countries.length ?? 0})
          </h2>
          {(mapData?.countries.length ?? 0) === 0 ? (
            <div className="py-6 text-center text-xs text-stone-400">No countries recorded yet.</div>
          ) : (
            <div className="max-h-72 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-stone-50 text-[11px] uppercase text-stone-500">
                  <tr>
                    <th className="px-2.5 py-2">Country</th>
                    <th className="px-2.5 py-2">Items</th>
                    <th className="px-2.5 py-2">Years</th>
                    <th className="px-2.5 py-2 text-right">Explorer</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {mapData!.countries.map((c) => (
                    <tr key={c.country} className="hover:bg-stone-50/70">
                      <td className="px-2.5 py-2 font-medium text-stone-900">{c.country}</td>
                      <td className="px-2.5 py-2 font-mono text-stone-600">{c.item_count}</td>
                      <td className="px-2.5 py-2 font-mono text-stone-500">
                        {c.min_year ? (c.min_year === c.max_year ? c.min_year : `${c.min_year}–${c.max_year}`) : '—'}
                      </td>
                      <td className="px-2.5 py-2 text-right">
                        <button
                          type="button"
                          onClick={() => navigate(buildExplorerUrl({ ...effectiveFilters, country: c.country }))}
                          className="font-medium text-teal-700 hover:underline"
                        >
                          Filter →
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">
            Cities ({mapData?.cities.length ?? 0})
          </h2>
          {(mapData?.cities.length ?? 0) === 0 ? (
            <div className="py-6 text-center text-xs text-stone-400">No cities resolved yet.</div>
          ) : (
            <div className="max-h-72 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-stone-50 text-[11px] uppercase text-stone-500">
                  <tr>
                    <th className="px-2.5 py-2">City</th>
                    <th className="px-2.5 py-2">Country</th>
                    <th className="px-2.5 py-2">Items</th>
                    <th className="px-2.5 py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {mapData!.cities.map((c) => (
                    <tr key={`${c.city}-${c.country}`} className="hover:bg-stone-50/70">
                      <td className="px-2.5 py-2 font-medium text-stone-900">
                        <button
                          type="button"
                          onClick={() => focusCoords(c.latitude, c.longitude)}
                          className="text-left hover:text-teal-700 hover:underline"
                        >
                          {c.city}
                          {c.region ? `, ${c.region}` : ''}
                        </button>
                      </td>
                      <td className="px-2.5 py-2 text-stone-600">{c.country || '—'}</td>
                      <td className="px-2.5 py-2 font-mono text-stone-600">{c.item_count}</td>
                      <td className="px-2.5 py-2 text-right">
                        <button
                          type="button"
                          onClick={() =>
                            navigate(
                              buildExplorerUrl({
                                ...effectiveFilters,
                                country: c.country || undefined,
                                city: c.city,
                              }),
                            )
                          }
                          className="font-medium text-teal-700 hover:underline"
                        >
                          Inspect →
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
