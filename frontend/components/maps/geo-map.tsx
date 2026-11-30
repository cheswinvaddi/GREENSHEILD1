"use client";

import type { Feature, Geometry as GeoGeometry } from "geojson";
import { fromArrayBuffer } from "geotiff";
import L, { type Layer as LeafletLayer, type LatLngBounds } from "leaflet";
import proj4 from "proj4";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  GeoJSON,
  ImageOverlay,
  MapContainer,
  TileLayer,
  useMapEvents,
} from "react-leaflet";
import { api } from "@/lib/api";
import { wardDisplayName, wardIdentifier } from "@/lib/wards";
import { useRemote } from "@/hooks/use-remote";
import type {
  GeographicBounds,
  GeoFeatureCollection,
  RasterWindow,
} from "@/types/api";
import { recommendationColor, type MapLayer } from "@/components/maps/map-legend";

proj4.defs(
  "EPSG:32644",
  "+proj=utm +zone=44 +datum=WGS84 +units=m +no_defs +type=crs",
);

const mapCenter: [number, number] = [17.385, 78.4867];
const coverColors: Record<number, string> = {
  1: "#d95757",
  2: "#308767",
  3: "#38a7d6",
  4: "#d8a34c",
  5: "#78a849",
};
const intensityColors: Record<number, string> = {
  1: "#3d82b7",
  2: "#a9c5d8",
  3: "#f4d35e",
  4: "#ee964b",
  5: "#c44536",
};
const susceptibilityColors: Record<number, string> = {
  1: "#17856d",
  2: "#72b56a",
  3: "#f2d35e",
  4: "#ee964b",
  5: "#c44536",
};
const lstStops = [
  [44, 123, 182],
  [171, 217, 233],
  [255, 255, 191],
  [253, 174, 97],
  [215, 25, 28],
] as const;

function geographicBounds(bounds: LatLngBounds): GeographicBounds {
  return {
    west: bounds.getWest(),
    south: bounds.getSouth(),
    east: bounds.getEast(),
    north: bounds.getNorth(),
  };
}

function BoundsWatcher({
  onChange,
}: {
  onChange: (bounds: GeographicBounds) => void;
}) {
  const map = useMapEvents({
    moveend: (event) => onChange(geographicBounds(event.target.getBounds())),
    zoomend: (event) => onChange(geographicBounds(event.target.getBounds())),
  });
  useEffect(() => {
    onChange(geographicBounds(map.getBounds()));
  }, [map, onChange]);
  return null;
}

function colorAt(value: number, min: number, max: number): readonly number[] {
  const ratio = max > min ? Math.min(1, Math.max(0, (value - min) / (max - min))) : 0.5;
  const scaled = ratio * (lstStops.length - 1);
  const index = Math.min(lstStops.length - 2, Math.floor(scaled));
  const fraction = scaled - index;
  return lstStops[index].map((start, channel) =>
    Math.round(start + (lstStops[index + 1][channel] - start) * fraction),
  );
}

export interface RasterOverlayResult {
  imageUrl: string;
  bounds: LatLngBounds;
  sampleAt: (latitude: number, longitude: number) => number | null;
}

export async function rasterToOverlay(
  raster: RasterWindow,
  layer: Exclude<MapLayer, "recommendations" | "none" | "wards">,
): Promise<RasterOverlayResult> {
  const tiff = await fromArrayBuffer(raster.data);
  const image = await tiff.getImage();
  const raw = await image.readRasters({ interleave: true });
  const values = raw as ArrayLike<number>;
  const width = image.getWidth();
  const height = image.getHeight();
  if (values.length !== width * height) {
    throw new Error("Raster window dimensions do not match its pixel data.");
  }

  const noDataValue = image.getGDALNoData();
  const isValid = (value: number) =>
    Number.isFinite(value) && (noDataValue === null || value !== noDataValue);
  let minimum = Number.POSITIVE_INFINITY;
  let maximum = Number.NEGATIVE_INFINITY;
  if (layer === "lst") {
    for (let index = 0; index < values.length; index += 1) {
      const value = Number(values[index]);
      if (isValid(value)) {
        minimum = Math.min(minimum, value);
        maximum = Math.max(maximum, value);
      }
    }
    if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) {
      throw new Error("This raster window contains no valid temperature pixels.");
    }
  }

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("The browser could not create a raster canvas.");
  const pixels = context.createImageData(width, height);

  for (let index = 0; index < values.length; index += 1) {
    const value = Number(values[index]);
    if (!isValid(value)) continue;
    let color: readonly number[] | undefined;
    if (layer === "lst") {
      color = colorAt(value, minimum, maximum);
    } else if (layer === "hotspots") {
      if (value === 1) color = [215, 48, 39];
    } else {
      const palette =
        layer === "land_cover"
          ? coverColors
          : layer === "intensity"
            ? intensityColors
            : susceptibilityColors;
      const hex = palette[value];
      if (hex) {
        color = [
          Number.parseInt(hex.slice(1, 3), 16),
          Number.parseInt(hex.slice(3, 5), 16),
          Number.parseInt(hex.slice(5, 7), 16),
        ];
      }
    }
    if (!color) continue;
    const offset = index * 4;
    pixels.data[offset] = color[0];
    pixels.data[offset + 1] = color[1];
    pixels.data[offset + 2] = color[2];
    pixels.data[offset + 3] = layer === "hotspots" ? 205 : 218;
  }
  context.putImageData(pixels, 0, 0);

  const [minX, minY, maxX, maxY] = image.getBoundingBox();
  const sourceProjection = raster.crs || "EPSG:32644";
  const southWest = proj4(sourceProjection, "EPSG:4326", [minX, minY]);
  const northEast = proj4(sourceProjection, "EPSG:4326", [maxX, maxY]);
  const geographic = L.latLngBounds(
    [southWest[1], southWest[0]],
    [northEast[1], northEast[0]],
  );
  return {
    imageUrl: canvas.toDataURL("image/png"),
    bounds: geographic,
    sampleAt: (latitude, longitude) => {
      const [x, y] = proj4("EPSG:4326", sourceProjection, [longitude, latitude]);
      if (x < minX || x > maxX || y < minY || y > maxY) return null;
      const column = Math.min(width - 1, Math.floor(((x - minX) / (maxX - minX)) * width));
      const row = Math.min(height - 1, Math.floor(((maxY - y) / (maxY - minY)) * height));
      const value = Number(values[row * width + column]);
      return isValid(value) ? value : null;
    },
  };
}

function RasterOverlay({
  layer,
  date,
  bounds,
}: {
  layer: Exclude<MapLayer, "recommendations" | "none" | "wards">;
  date: string;
  bounds: GeographicBounds | null;
}) {
  const loadRaster = useCallback((signal: AbortSignal) => {
    if (!bounds) return Promise.resolve(null);
    return api.rasterWindow(layer, date, bounds, signal);
  }, [bounds, date, layer]);
  const { data, error: requestError, loading } = useRemote(loadRaster);
  const [overlay, setOverlay] = useState<RasterOverlayResult | null>(null);
  const [renderFailure, setRenderFailure] = useState<{
    raster: RasterWindow;
    message: string;
  } | null>(null);

  useEffect(() => {
    let current = true;
    if (!data) return () => {
      current = false;
    };
    rasterToOverlay(data, layer)
      .then((result) => {
        if (current) {
          setOverlay(result);
          setRenderFailure(null);
        }
      })
      .catch((error: unknown) => {
        if (current) {
          setOverlay(null);
          setRenderFailure({
            raster: data,
            message:
              error instanceof Error ? error.message : "Could not render raster window.",
          });
        }
      });
    return () => {
      current = false;
    };
  }, [data, layer]);

  const renderError = renderFailure?.raster === data ? renderFailure.message : null;
  if (overlay) {
    return (
      <>
        <ImageOverlay
          bounds={overlay.bounds}
          opacity={layer === "lst" ? 0.78 : 0.86}
          url={overlay.imageUrl}
          zIndex={400}
        />
        {loading ? (
          <div className="map-status map-status-muted">Updating visible raster window…</div>
        ) : null}
      </>
    );
  }
  const message = requestError ?? renderError;
  if (message) {
    return <div className="map-status map-status-error">{message}</div>;
  }
  if (loading) {
    return <div className="map-status map-status-muted">Loading bounded raster window…</div>;
  }
  return null;
}

function popupContent(
  feature: Feature<GeoGeometry, Record<string, unknown>>,
  wardDetails?: Record<string, string>,
): HTMLElement {
  const properties = feature.properties ?? {};
  const root = document.createElement("div");
  const title = document.createElement("strong");
  const wardName = wardDisplayName(properties);
  const wardId = wardIdentifier(properties);
  const recommendation =
    typeof properties.intervention_type === "string"
      ? properties.intervention_type.replaceAll("_", " ")
      : null;
  title.textContent = recommendation ?? wardName ?? "GHMC map feature";
  root.append(title);
  const rows: Array<[string, string | null]> = [
    ["Ward", wardId],
    [
      "Area",
      typeof properties.area_km2 === "number"
        ? `${properties.area_km2.toFixed(2)} km²`
        : null,
    ],
    [
      "Priority",
      typeof properties.priority_level === "string"
        ? properties.priority_level
        : null,
    ],
    [
      "Screened area",
      typeof properties.screened_area_km2 === "number"
        ? `${properties.screened_area_km2.toFixed(3)} km²`
        : null,
    ],
    [recommendation ? "Ward screening summary" : "Ward assessment", wardId ? wardDetails?.[wardId] ?? null : null],
  ];
  for (const [label, value] of rows) {
    if (!value) continue;
    const line = document.createElement("div");
    line.textContent = `${label}: ${value}`;
    root.append(line);
  }
  return root;
}

function featureStyle(feature?: Feature<GeoGeometry, Record<string, unknown>>) {
  return {
    color: recommendationColor(feature?.properties?.intervention_type),
    fillColor: recommendationColor(feature?.properties?.intervention_type),
    fillOpacity: 0.65,
    opacity: 0.9,
    weight: 1.1,
  };
}

export interface GeoMapProps {
  layer: MapLayer;
  date?: string;
  recommendations?: GeoFeatureCollection | null;
  wardDetails?: Record<string, string>;
  height?: string;
}

export function GeoMap({
  layer,
  date = "",
  recommendations,
  wardDetails,
  height = "min(68vh, 680px)",
}: GeoMapProps) {
  const loadWards = useCallback(
    (signal: AbortSignal) => api.wardBoundaries(signal),
    [],
  );
  const { data: wards, error: wardError, loading: wardsLoading } = useRemote(loadWards);
  const [bounds, setBounds] = useState<GeographicBounds | null>(null);
  const updateBounds = useCallback((nextBounds: GeographicBounds) => {
    setBounds(nextBounds);
  }, []);
  const displayWards = useMemo(() => wards, [wards]);

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
      <MapContainer
        center={mapCenter}
        className="w-full"
        maxZoom={18}
        minZoom={8}
        scrollWheelZoom
        style={{ height }}
        zoom={10}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          maxZoom={19}
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <BoundsWatcher onChange={updateBounds} />
        {layer !== "none" &&
        layer !== "recommendations" &&
        layer !== "wards" &&
        (date || layer === "land_cover" || layer === "susceptibility") ? (
          <RasterOverlay
            bounds={bounds}
            date={date}
            key={`${layer}:${date}`}
            layer={layer}
          />
        ) : null}
        {displayWards ? (
          <GeoJSON
            data={displayWards}
            onEachFeature={(feature, featureLayer: LeafletLayer) => {
              const typedFeature = feature as Feature<
                GeoGeometry,
                Record<string, unknown>
              >;
              featureLayer.bindPopup(popupContent(typedFeature, wardDetails));
            }}
            style={{
              color: "#126b50",
              fillColor: "#ffffff",
              fillOpacity: 0.025,
              opacity: 0.72,
              weight: 1,
            }}
          />
        ) : null}
        {layer === "recommendations" && recommendations ? (
          <GeoJSON
            data={recommendations}
            onEachFeature={(feature, featureLayer: LeafletLayer) => {
              featureLayer.bindPopup(
                popupContent(
                  feature as Feature<GeoGeometry, Record<string, unknown>>,
                  wardDetails,
                ),
              );
            }}
            style={(feature) =>
              featureStyle(
                feature as Feature<GeoGeometry, Record<string, unknown>> | undefined,
              )
            }
          />
        ) : null}
      </MapContainer>
      {wardsLoading ? (
        <div className="map-status map-status-muted">Loading GHMC ward boundaries…</div>
      ) : null}
      {wardError ? (
        <div className="map-status map-status-error">
          Could not load GHMC ward boundaries: {wardError}
        </div>
      ) : null}
      {layer === "recommendations" && !recommendations ? (
        <div className="map-status map-status-muted">Loading recommendation features…</div>
      ) : null}
    </div>
  );
}
