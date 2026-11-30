import type {
  Acquisition,
  DatabasePage,
  DatabaseHeatStatistic,
  DatabaseRecommendation,
  DatabaseScenario,
  DatabaseSusceptibility,
  DatabaseWard,
  DashboardSummary,
  GeographicBounds,
  GeoFeatureCollection,
  HealthResponse,
  HotspotInfo,
  RasterWindow,
  RasterProductLayer,
  ScenarioCatalog,
  WardRecommendationStatisticsResponse,
  WardStatisticsResponse,
} from "@/types/api";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const configuredBase =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const normalizedBase = configuredBase.replace(/\/+$/, "");
const publicApiOrigin = normalizedBase.endsWith("/api/v1")
  ? normalizedBase.slice(0, -"/api/v1".length)
  : normalizedBase;
const apiRoot = normalizedBase.endsWith("/api/v1")
  ? normalizedBase
  : `${normalizedBase}/api/v1`;

type QueryValue = string | number | undefined;

function urlFor(path: string, query?: Record<string, QueryValue>): URL {
  const url = new URL(`${apiRoot}${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined) url.searchParams.set(key, String(value));
  }
  return url;
}

async function requestJson<T>(
  path: string,
  query?: Record<string, QueryValue>,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(urlFor(path, query), {
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(
      error instanceof Error ? error.message : "Could not reach the GREEN SHIELD API.",
      0,
    );
  }
  if (!response.ok) {
    let message = `Request failed with status ${response.status}.`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        message = body.detail;
      }
    } catch {
      // Keep the HTTP status message when the server does not return JSON.
    }
    throw new ApiError(message, response.status);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError("The API returned an invalid JSON response.", response.status);
  }
}

async function requestRaster(
  path: string,
  bounds: GeographicBounds,
  signal?: AbortSignal,
): Promise<RasterWindow> {
  const url = urlFor(path, {
    west: bounds.west,
    south: bounds.south,
    east: bounds.east,
    north: bounds.north,
  });
  const key = url.toString();
  const cached = rasterCache.get(key);
  if (cached) {
    rasterCache.delete(key);
    rasterCache.set(key, cached);
    return { ...cached, data: cached.data.slice(0) };
  }

  let response: Response;
  try {
    response = await fetch(
      url,
      { headers: { Accept: "image/tiff" }, signal },
    );
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(
      error instanceof Error ? error.message : "Could not reach the raster API.",
      0,
    );
  }
  if (!response.ok) {
    let message = `Raster request failed with status ${response.status}.`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        message = body.detail;
      }
    } catch {
      // Preserve the status message for non-JSON responses.
    }
    throw new ApiError(message, response.status);
  }
  const width = Number(response.headers.get("X-Raster-Width"));
  const height = Number(response.headers.get("X-Raster-Height"));
  if (!Number.isFinite(width) || !Number.isFinite(height) || width < 1 || height < 1) {
    throw new ApiError("Raster response is missing valid window dimensions.", response.status);
  }
  const result = {
    data: await response.arrayBuffer(),
    width,
    height,
    crs: response.headers.get("X-Raster-CRS") ?? "unknown",
  };
  cacheRaster(key, result);
  return { ...result, data: result.data.slice(0) };
}

const rasterCache = new Map<string, RasterWindow>();
const rasterCacheMaxEntries = 6;
const rasterCacheMaxBytes = 20 * 1024 * 1024;
const rasterCacheMaxEntryBytes = 8 * 1024 * 1024;
let rasterCacheBytes = 0;

function cacheRaster(key: string, value: RasterWindow): void {
  if (value.data.byteLength > rasterCacheMaxEntryBytes) return;
  const previous = rasterCache.get(key);
  if (previous) rasterCacheBytes -= previous.data.byteLength;
  rasterCache.delete(key);
  rasterCache.set(key, { ...value, data: value.data.slice(0) });
  rasterCacheBytes += value.data.byteLength;
  while (
    rasterCache.size > rasterCacheMaxEntries ||
    rasterCacheBytes > rasterCacheMaxBytes
  ) {
    const oldestKey = rasterCache.keys().next().value;
    if (oldestKey === undefined) break;
    const oldest = rasterCache.get(oldestKey);
    if (oldest) rasterCacheBytes -= oldest.data.byteLength;
    rasterCache.delete(oldestKey);
  }
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    error.name === "AbortError"
  );
}

function databaseWardFeatures(
  page: DatabasePage<DatabaseWard>,
): GeoFeatureCollection {
  return {
    type: "FeatureCollection",
    features: page.items.map((ward) => ({
      type: "Feature",
      id: ward.ward_id,
      geometry: ward.geometry,
      properties: {
        ward_id: ward.ward_id,
        ward_name: ward.ward_name,
        area_km2: ward.area_km2,
      },
    })),
  };
}

function databaseRecommendationFeatures(
  page: DatabasePage<DatabaseRecommendation>,
): GeoFeatureCollection {
  return {
    type: "FeatureCollection",
    features: page.items.map((recommendation) => ({
      type: "Feature",
      id: recommendation.id,
      geometry: recommendation.geometry,
      properties: {
        ward_id: recommendation.source_ward_id ?? recommendation.ward_id,
        intervention_type: recommendation.intervention_type,
        priority_level: recommendation.priority_level,
        supporting_indicators: recommendation.supporting_indicators,
        screened_area_km2: recommendation.screened_area_km2,
        source: "database",
      },
    })),
  };
}

function isDatabaseUnavailable(error: unknown): boolean {
  return error instanceof ApiError && error.status === 503;
}

export const api = {
  health: (signal?: AbortSignal) => requestJson<HealthResponse>("/health", undefined, signal),
  dashboardSummary: (signal?: AbortSignal) =>
    requestJson<DashboardSummary>("/dashboard/summary", undefined, signal),
  acquisitions: (signal?: AbortSignal) =>
    requestJson<Acquisition[]>("/acquisitions", undefined, signal),
  hotspotInfo: (date: string, signal?: AbortSignal) =>
    requestJson<HotspotInfo>(`/hotspots/${encodeURIComponent(date)}/info`, undefined, signal),
  wardStatistics: (wardId?: string, signal?: AbortSignal) =>
    requestJson<WardStatisticsResponse>("/wards/statistics", { ward_id: wardId }, signal),
  wardRecommendationStatistics: (wardId?: string, signal?: AbortSignal) =>
    requestJson<WardRecommendationStatisticsResponse>("/wards/recommendations", {
      ward_id: wardId,
    }, signal),
  scenarioCatalog: (
    interventionType?: string,
    percentage?: number,
    signal?: AbortSignal,
  ) =>
    requestJson<ScenarioCatalog>("/intervention-scenarios", {
      intervention_type: interventionType,
      percentage,
    }, signal),
  databaseScenarios: (interventionType?: string, signal?: AbortSignal) =>
    requestJson<DatabasePage<DatabaseScenario>>("/db/scenarios", {
      intervention_type: interventionType,
      limit: 1000,
    }, signal),
  databaseSusceptibility: (
    category?: string,
    wardId?: string,
    signal?: AbortSignal,
  ) =>
    requestJson<DatabasePage<DatabaseSusceptibility>>("/db/susceptibility", {
      category,
      limit: 1000,
      ward_id: wardId,
    }, signal),
  databaseHeatStatistics: (
    wardId?: string,
    acquisitionDate?: string,
    signal?: AbortSignal,
  ) =>
    requestJson<DatabasePage<DatabaseHeatStatistic>>("/db/heat-statistics", {
      ward_id: wardId,
      acquisition_date: acquisitionDate,
      limit: 1000,
    }, signal),
  async wardBoundaries(signal?: AbortSignal): Promise<GeoFeatureCollection> {
    try {
      const page = await requestJson<DatabasePage<DatabaseWard>>("/db/wards", {
        limit: 1000,
      }, signal);
      if (page.items.length > 0) return databaseWardFeatures(page);
    } catch (error) {
      if (!isDatabaseUnavailable(error)) throw error;
    }
    return requestJson<GeoFeatureCollection>("/wards/boundaries", undefined, signal);
  },
  async coolingRecommendations(
    interventionType?: string,
    wardId?: string,
    signal?: AbortSignal,
  ): Promise<GeoFeatureCollection> {
    try {
      const page = await requestJson<DatabasePage<DatabaseRecommendation>>(
        "/db/recommendations",
        { intervention_type: interventionType, ward_id: wardId, limit: 1000 },
        signal,
      );
      if (page.items.length > 0) return databaseRecommendationFeatures(page);
    } catch (error) {
      if (!isDatabaseUnavailable(error)) throw error;
    }
    return requestJson<GeoFeatureCollection>("/cooling-recommendations", {
      intervention_type: interventionType,
      ward_id: wardId,
    }, signal);
  },
  heatRaster: (
    date: string,
    layer: "lst" | "intensity",
    bounds: GeographicBounds,
    signal?: AbortSignal,
  ) =>
    requestRaster(
      `/heat-maps/${encodeURIComponent(date)}?layer=${layer}`,
      bounds,
      signal,
    ),
  hotspotRaster: (date: string, bounds: GeographicBounds, signal?: AbortSignal) =>
    requestRaster(`/hotspots/${encodeURIComponent(date)}`, bounds, signal),
  landCoverRaster: (bounds: GeographicBounds, signal?: AbortSignal) =>
    requestRaster("/land-cover", bounds, signal),
  susceptibilityRaster: (bounds: GeographicBounds, signal?: AbortSignal) =>
    requestRaster("/heat-susceptibility/class", bounds, signal),
  rasterWindow: (
    layer: RasterProductLayer,
    date: string,
    bounds: GeographicBounds,
    signal?: AbortSignal,
  ) => {
    if (layer === "lst" || layer === "intensity") {
      return api.heatRaster(date, layer, bounds, signal);
    }
    if (layer === "hotspots") return api.hotspotRaster(date, bounds, signal);
    if (layer === "land_cover") return api.landCoverRaster(bounds, signal);
    return api.susceptibilityRaster(bounds, signal);
  },
  assetUrl(path: string): string {
    if (/^https?:\/\//i.test(path)) return path;
    if (path.startsWith("/api/")) return `${publicApiOrigin}${path}`;
    return `${apiRoot}${path.startsWith("/") ? path : `/${path}`}`;
  },
};

export function isOptionalDatabaseUnavailable(error: unknown): boolean {
  return isDatabaseUnavailable(error);
}
