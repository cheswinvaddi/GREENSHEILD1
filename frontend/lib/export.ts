import type { Geometry } from "geojson";
import type { GeoFeatureCollection } from "@/types/api";

export interface ExportMetadata {
  name: string;
  description: string;
  coordinateReferenceSystem: string;
}

export function geoJsonExportPayload(
  collection: GeoFeatureCollection,
  metadata: ExportMetadata,
): GeoFeatureCollection & {
  name: string;
  description: string;
  crs: { type: "name"; properties: { name: string } };
} {
  return {
    ...collection,
    name: metadata.name,
    description: metadata.description,
    crs: {
      type: "name",
      properties: { name: metadata.coordinateReferenceSystem },
    },
  };
}

export function csvExportContent(
  rows: Array<Record<string, string | number | boolean | null>>,
  metadata: ExportMetadata,
): string {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  const encode = (value: string | number | boolean | null | undefined) => {
    const raw = value === null || value === undefined ? "" : String(value);
    const text =
      typeof value === "string" && /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
    return `"${text.replaceAll('"', '""')}"`;
  };
  const lines = [
    `# ${metadata.name}`,
    `# Description: ${metadata.description}`,
    `# Coordinate reference system: ${metadata.coordinateReferenceSystem}`,
    columns.map(encode).join(","),
    ...rows.map((row) => columns.map((column) => encode(row[column])).join(",")),
  ];
  return `${lines.join("\r\n")}\r\n`;
}

export function boundsForGeometry(
  geometry: Geometry | null,
): { west: number; south: number; east: number; north: number } | null {
  if (!geometry) return null;
  const positions: number[][] = [];
  const visit = (value: unknown) => {
    if (!Array.isArray(value)) return;
    if (
      value.length >= 2 &&
      typeof value[0] === "number" &&
      typeof value[1] === "number"
    ) {
      positions.push([value[0], value[1]]);
      return;
    }
    value.forEach(visit);
  };

  if ("coordinates" in geometry) visit(geometry.coordinates);
  if (geometry.type === "GeometryCollection") {
    geometry.geometries.forEach((item) => {
      const bounds = boundsForGeometry(item);
      if (bounds) {
        positions.push([bounds.west, bounds.south], [bounds.east, bounds.north]);
      }
    });
  }
  if (positions.length === 0) return null;
  let west = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  for (const [longitude, latitude] of positions) {
    west = Math.min(west, longitude);
    east = Math.max(east, longitude);
    south = Math.min(south, latitude);
    north = Math.max(north, latitude);
  }
  return west < east && south < north ? { west, south, east, north } : null;
}

export function downloadTextFile(
  content: string,
  filename: string,
  contentType: string,
): void {
  const url = URL.createObjectURL(new Blob([content], { type: contentType }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  if (typeof URL.revokeObjectURL === "function") {
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}

export function downloadRasterFile(data: ArrayBuffer, filename: string): void {
  const url = URL.createObjectURL(new Blob([data], { type: "image/tiff" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  if (typeof URL.revokeObjectURL === "function") {
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
