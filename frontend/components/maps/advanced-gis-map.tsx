"use client";

import type { Feature, Geometry as GeoGeometry } from "geojson";
import L, { type Layer as LeafletLayer } from "leaflet";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  GeoJSON,
  ImageOverlay,
  MapContainer,
  ScaleControl,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import { api } from "@/lib/api";
import { wardDisplayName, wardIdentifier } from "@/lib/wards";
import { useRemote } from "@/hooks/use-remote";
import type {
  GeographicBounds,
  GeoFeatureCollection,
  RasterProductLayer,
} from "@/types/api";
import {
  recommendationColor,
  type ManagedMapLayer,
} from "@/components/maps/map-legend";
import {
  rasterToOverlay,
  type RasterOverlayResult,
} from "@/components/maps/geo-map";
import type { MapLayerOpacity, MapLayerVisibility } from "@/components/maps/layer-manager";

const initialCenter: [number, number] = [17.385, 78.4867];

export interface RasterInspection {
  layer: RasterProductLayer;
  date: string;
  latitude: number;
  longitude: number;
  value: number;
}

export interface MapLayerStatus {
  loading: boolean;
  error: string | null;
}

export type RasterStatusKey = RasterProductLayer | "lst_comparison";

export interface AdvancedGisMapProps {
  date: string;
  comparisonDate?: string;
  comparisonOpacity?: number;
  visibility: MapLayerVisibility;
  opacity: MapLayerOpacity;
  wards?: GeoFeatureCollection | null;
  recommendations?: GeoFeatureCollection | null;
  selectedWardId?: string | null;
  focusToken?: number;
  resetToken?: number;
  onWardSelect?: (properties: Record<string, unknown> | null) => void;
  onRecommendationSelect?: (properties: Record<string, unknown>) => void;
  onRasterIdentify?: (inspection: RasterInspection | null) => void;
  onBoundsChange?: (bounds: GeographicBounds) => void;
  onLayerStatus?: (layer: RasterStatusKey, status: MapLayerStatus) => void;
  height?: string;
}

function propertiesOf(feature: Feature<GeoGeometry, Record<string, unknown>>) {
  return feature.properties ?? {};
}

function popupContent(
  feature: Feature<GeoGeometry, Record<string, unknown>>,
): HTMLElement {
  const properties = propertiesOf(feature);
  const root = document.createElement("div");
  const heading = document.createElement("strong");
  heading.textContent =
    wardDisplayName(properties) ||
    (typeof properties.intervention_type === "string" &&
      properties.intervention_type.replaceAll("_", " ")) ||
    "GHMC map feature";
  root.append(heading);

  for (const [key, value] of Object.entries(properties).slice(0, 10)) {
    if (
      key === "ward_name" ||
      key === "name" ||
      key === "ward_id" ||
      key === "@id" ||
      value === null ||
      value === undefined
    ) {
      continue;
    }
    const line = document.createElement("div");
    const readableValue =
      typeof value === "object" ? JSON.stringify(value) : String(value);
    line.textContent = `${key.replaceAll("_", " ")}: ${readableValue}`;
    root.append(line);
  }
  return root;
}

function RasterLayer({
  layer,
  date,
  bounds,
  opacity,
  onStatus,
  statusKey = layer,
  onSampler,
  sampleEnabled = true,
}: {
  layer: RasterProductLayer;
  date: string;
  bounds: GeographicBounds | null;
  opacity: number;
  onStatus?: (layer: RasterStatusKey, status: MapLayerStatus) => void;
  statusKey?: RasterStatusKey;
  onSampler: (
    layer: RasterProductLayer,
    sampler: RasterOverlayResult["sampleAt"] | null,
  ) => void;
  sampleEnabled?: boolean;
}) {
  const loadRaster = useCallback(
    (signal: AbortSignal) =>
      bounds ? api.rasterWindow(layer, date, bounds, signal) : Promise.resolve(null),
    [bounds, date, layer],
  );
  const { data, error: requestError, loading } = useRemote(loadRaster);
  const [overlay, setOverlay] = useState<RasterOverlayResult | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);

  useEffect(() => {
    if (!data) return;
    let active = true;
    rasterToOverlay(data, layer)
      .then((result) => {
        if (!active) return;
        setOverlay(result);
        setRenderError(null);
        if (sampleEnabled) onSampler(layer, result.sampleAt);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setOverlay(null);
        setRenderError(
          error instanceof Error ? error.message : "Could not render raster window.",
        );
        if (sampleEnabled) onSampler(layer, null);
      });
    return () => {
      active = false;
    };
  }, [data, layer, onSampler, sampleEnabled]);

  const error = requestError ?? renderError;
  useEffect(() => {
    onStatus?.(statusKey, { loading, error });
  }, [error, loading, onStatus, statusKey]);
  useEffect(
    () => () => {
      if (sampleEnabled) onSampler(layer, null);
      onStatus?.(statusKey, { loading: false, error: null });
    },
    [layer, onSampler, onStatus, sampleEnabled, statusKey],
  );

  if (!overlay) return null;
  return (
    <ImageOverlay
      bounds={overlay.bounds}
      opacity={opacity}
      url={overlay.imageUrl}
      zIndex={layer === "hotspots" ? 420 : 400}
    />
  );
}

function MapNavigation({
  wards,
  selectedWardId,
  focusToken,
  resetToken,
  visibleRasterLayers,
  samplers,
  date,
  onRasterIdentify,
  onBoundsChange,
}: {
  wards: GeoFeatureCollection | null;
  selectedWardId?: string | null;
  focusToken: number;
  resetToken: number;
  visibleRasterLayers: RasterProductLayer[];
  samplers: Partial<Record<RasterProductLayer, RasterOverlayResult["sampleAt"]>>;
  date: string;
  onRasterIdentify?: (inspection: RasterInspection | null) => void;
  onBoundsChange?: (bounds: GeographicBounds) => void;
}) {
  const map = useMap();
  const firstReset = useRef(true);

  useEffect(() => {
    if (!wards?.features.length) return;
    const bounds = L.geoJSON(wards as never).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds.pad(0.04), { maxZoom: 11 });
  }, [map, wards]);

  useEffect(() => {
    const bounds = map.getBounds();
    onBoundsChange?.({
      west: bounds.getWest(),
      south: bounds.getSouth(),
      east: bounds.getEast(),
      north: bounds.getNorth(),
    });
  }, [map, onBoundsChange]);

  useEffect(() => {
    if (!selectedWardId || !wards?.features.length) return;
    const feature = wards.features.find((item) => {
      const properties = item.properties ?? {};
      return (
        wardIdentifier(properties) === selectedWardId ||
        wardDisplayName(properties) === selectedWardId
      );
    });
    if (!feature) return;
    const bounds = L.geoJSON(feature as never).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds.pad(0.12), { maxZoom: 14 });
  }, [focusToken, map, selectedWardId, wards]);

  useEffect(() => {
    if (firstReset.current) {
      firstReset.current = false;
      return;
    }
    if (!wards?.features.length) {
      map.setView(initialCenter, 10);
      return;
    }
    const bounds = L.geoJSON(wards as never).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds.pad(0.04), { maxZoom: 11 });
  }, [map, resetToken, wards]);

  useMapEvents({
    click: (event) => {
      const target = event.originalEvent.target;
      if (
        target instanceof HTMLElement &&
        target.closest(".leaflet-interactive")
      ) {
        return;
      }
      const { lat, lng } = event.latlng;
      const priority: RasterProductLayer[] = [
        "lst",
        "hotspots",
        "intensity",
        "susceptibility",
        "land_cover",
      ];
      let found: RasterInspection | null = null;
      for (const layer of priority) {
        if (!visibleRasterLayers.includes(layer)) continue;
        const value = samplers[layer]?.(lat, lng);
        if (value === null || value === undefined) continue;
        found = { layer, date, latitude: lat, longitude: lng, value };
        break;
      }
      onRasterIdentify?.(found);
    },
    moveend: (event) => {
      const bounds = event.target.getBounds();
      onBoundsChange?.({
        west: bounds.getWest(),
        south: bounds.getSouth(),
        east: bounds.getEast(),
        north: bounds.getNorth(),
      });
    },
    zoomend: (event) => {
      const bounds = event.target.getBounds();
      onBoundsChange?.({
        west: bounds.getWest(),
        south: bounds.getSouth(),
        east: bounds.getEast(),
        north: bounds.getNorth(),
      });
    },
  });
  return null;
}

function CoordinateReadout() {
  const [position, setPosition] = useState<[number, number] | null>(null);
  useMapEvents({
    mousemove: (event) => setPosition([event.latlng.lat, event.latlng.lng]),
  });
  return (
    <div
      aria-label="Map cursor coordinates"
      className="absolute bottom-2 right-2 z-[500] rounded-md bg-white/95 px-2 py-1 text-[10px] font-medium tabular-nums text-slate-600 shadow"
      data-testid="map-coordinates"
    >
      {position
        ? `${position[0].toFixed(5)}° N, ${position[1].toFixed(5)}° E · EPSG:4326`
        : "Move over map for coordinates"}
    </div>
  );
}

function MapResizeListener() {
  const map = useMap();
  useEffect(() => {
    const timer = window.setTimeout(() => map.invalidateSize(), 120);
    const handleFullScreen = () => window.setTimeout(() => map.invalidateSize(), 120);
    document.addEventListener("fullscreenchange", handleFullScreen);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("fullscreenchange", handleFullScreen);
    };
  }, [map]);
  return null;
}

export function AdvancedGisMap({
  date,
  comparisonDate,
  comparisonOpacity = 0.45,
  visibility,
  opacity,
  wards: suppliedWards,
  recommendations: suppliedRecommendations,
  selectedWardId,
  focusToken = 0,
  resetToken = 0,
  onWardSelect,
  onRecommendationSelect,
  onRasterIdentify,
  onBoundsChange,
  onLayerStatus,
  height = "min(68vh, 720px)",
}: AdvancedGisMapProps) {
  const loadWards = useCallback((signal: AbortSignal) => api.wardBoundaries(signal), []);
  const {
    data: fetchedWards,
    error: fetchedWardError,
    loading: fetchedWardsLoading,
  } = useRemote(loadWards, suppliedWards === undefined);
  const usingSuppliedWards = suppliedWards !== undefined;
  const wardsLoading = !usingSuppliedWards && fetchedWardsLoading;
  const wardError = usingSuppliedWards ? null : fetchedWardError;
  const wards = usingSuppliedWards ? suppliedWards : fetchedWards;
  const loadRecommendations = useCallback(
    (signal: AbortSignal) => api.coolingRecommendations(undefined, undefined, signal),
    [],
  );
  const recommendationState = useRemote(
    loadRecommendations,
    visibility.recommendations && suppliedRecommendations === undefined,
  );
  const recommendations =
    suppliedRecommendations === undefined
      ? recommendationState.data
      : suppliedRecommendations;
  const [bounds, setBounds] = useState<GeographicBounds | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [resetCount, setResetCount] = useState(0);
  const [fullscreenError, setFullscreenError] = useState<string | null>(null);
  const [samplers, setSamplers] = useState<
    Partial<Record<RasterProductLayer, RasterOverlayResult["sampleAt"]>>
  >({});
  const mapElement = useRef<HTMLDivElement>(null);

  const handleSampler = useCallback(
    (
      layer: RasterProductLayer,
      sampler: RasterOverlayResult["sampleAt"] | null,
    ) => {
      setSamplers((current) => {
        const next = { ...current };
        if (sampler) next[layer] = sampler;
        else delete next[layer];
        return next;
      });
    },
    [],
  );
  const visibleRasterLayers = useMemo(
    () =>
      (["lst", "intensity", "hotspots", "land_cover", "susceptibility"] as const)
        .filter((layer) => visibility[layer]),
    [visibility],
  );
  const handleBoundsChange = useCallback(
    (next: GeographicBounds) => {
      setBounds(next);
      onBoundsChange?.(next);
    },
    [onBoundsChange],
  );
  const toggleFullscreen = useCallback(async () => {
    setFullscreenError(null);
    try {
      if (document.fullscreenElement) {
        if (typeof document.exitFullscreen !== "function") {
          throw new Error("This browser does not support exiting full-screen mode.");
        }
        await document.exitFullscreen();
        return;
      }
      const element = mapElement.current;
      if (!element || typeof element.requestFullscreen !== "function") {
        throw new Error("This browser does not support full-screen mode.");
      }
      await element.requestFullscreen();
    } catch (error) {
      setFullscreenError(
        error instanceof Error ? error.message : "Full-screen mode is unavailable.",
      );
    }
  }, []);

  useEffect(() => {
    const updateFullscreen = () =>
      setFullscreen(document.fullscreenElement === mapElement.current);
    document.addEventListener("fullscreenchange", updateFullscreen);
    return () => document.removeEventListener("fullscreenchange", updateFullscreen);
  }, []);

  const wardData = wards ?? null;
  const recommendationData = recommendations ?? null;

  return (
    <div
      className={`relative overflow-hidden rounded-xl border border-slate-200 bg-slate-100 ${
        fullscreen ? "h-screen w-screen rounded-none" : ""
      }`}
      ref={mapElement}
    >
      <MapContainer
        center={initialCenter}
        className="w-full"
        maxZoom={18}
        minZoom={8}
        scrollWheelZoom
        style={{ height: fullscreen ? "100vh" : height }}
        zoom={10}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          maxZoom={19}
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <ScaleControl imperial={false} position="bottomleft" />
        <MapResizeListener />
        <CoordinateReadout />
        <MapNavigation
          date={date}
          onBoundsChange={handleBoundsChange}
          onRasterIdentify={onRasterIdentify}
          focusToken={focusToken}
          resetToken={resetToken + resetCount}
          samplers={samplers}
          selectedWardId={selectedWardId}
          visibleRasterLayers={visibleRasterLayers}
          wards={wardData}
        />
        {visibleRasterLayers.map((layer) =>
          bounds ? (
            <RasterLayer
              date={date}
              key={`${layer}:${date}`}
              layer={layer}
              onSampler={handleSampler}
              onStatus={onLayerStatus}
              opacity={opacity[layer]}
              bounds={bounds}
            />
          ) : null,
        )}
        {comparisonDate && visibility.lst && bounds ? (
          <RasterLayer
            date={comparisonDate}
            key={`lst:${comparisonDate}`}
            layer="lst"
            onSampler={handleSampler}
            onStatus={onLayerStatus}
            opacity={comparisonOpacity}
            bounds={bounds}
            sampleEnabled={false}
            statusKey="lst_comparison"
          />
        ) : null}
        {wardData && visibility.wards ? (
          <GeoJSON
            data={wardData}
            onEachFeature={(feature, featureLayer: LeafletLayer) => {
              const typedFeature = feature as Feature<
                GeoGeometry,
                Record<string, unknown>
              >;
              featureLayer.bindPopup(popupContent(typedFeature));
              featureLayer.on("click", () =>
                onWardSelect?.(propertiesOf(typedFeature)),
              );
            }}
            style={(feature) => {
              const properties = feature?.properties ?? {};
              const selected =
                selectedWardId !== null &&
                selectedWardId !== undefined &&
                wardIdentifier(properties) === selectedWardId;
              return {
                color: selected ? "#b45309" : "#126b50",
                fillColor: selected ? "#f59e0b" : "#ffffff",
                fillOpacity: (selected ? 0.16 : 0.025) * opacity.wards,
                opacity: opacity.wards,
                weight: selected ? 2.2 : 1,
              };
            }}
          />
        ) : null}
        {visibility.recommendations && recommendationData ? (
          <GeoJSON
            data={recommendationData}
            onEachFeature={(feature, featureLayer: LeafletLayer) => {
              const typedFeature = feature as Feature<
                GeoGeometry,
                Record<string, unknown>
              >;
              featureLayer.bindPopup(popupContent(typedFeature));
              featureLayer.on("click", () =>
                onRecommendationSelect?.(propertiesOf(typedFeature)),
              );
            }}
            style={(feature) => {
              const color = recommendationColor(feature?.properties?.intervention_type);
              return {
                color,
                fillColor: color,
                fillOpacity: 0.72 * opacity.recommendations,
                opacity: opacity.recommendations,
                weight: 1.2,
              };
            }}
          />
        ) : null}
      </MapContainer>
      <div className="absolute right-3 top-3 z-[500] flex gap-2">
        <button
          className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-xs font-semibold text-slate-700 shadow hover:bg-white"
          onClick={() => setResetCount((count) => count + 1)}
          type="button"
          aria-label="Reset map extent"
          title="Reset map extent"
        >
          Reset extent
        </button>
        <button
          className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-xs font-semibold text-slate-700 shadow hover:bg-white"
          onClick={toggleFullscreen}
          type="button"
          aria-label={fullscreen ? "Exit full screen map" : "Enter full screen map"}
          title={fullscreen ? "Exit full screen" : "Full screen"}
        >
          {fullscreen ? "Exit full screen" : "Full screen"}
        </button>
      </div>
      {fullscreenError ? (
        <div className="map-status map-status-error" role="alert">
          Could not change map display: {fullscreenError}
        </div>
      ) : null}
      {wardsLoading ? (
        <div className="map-status map-status-muted">Loading GHMC ward boundaries…</div>
      ) : null}
      {wardError ? (
        <div className="map-status map-status-error">
          Could not load GHMC ward boundaries: {wardError}
        </div>
      ) : null}
      {visibility.recommendations && recommendationState.loading && !recommendationData ? (
        <div className="map-status map-status-muted">Loading recommendation features…</div>
      ) : null}
      {visibility.recommendations && recommendationState.error && !recommendationData ? (
        <div className="map-status map-status-error">
          Could not load recommendation features: {recommendationState.error}
        </div>
      ) : null}
    </div>
  );
}

export type SelectedWardFeature = Feature<GeoGeometry, Record<string, unknown>>;
export type { ManagedMapLayer };
