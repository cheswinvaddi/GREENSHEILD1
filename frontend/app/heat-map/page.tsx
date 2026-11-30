"use client";

import type { Feature } from "geojson";
import { useCallback, useMemo, useState } from "react";
import type { Geometry } from "geojson";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { AdvancedGisMap } from "@/components/maps/map-client";
import type {
  RasterInspection,
  RasterStatusKey,
} from "@/components/maps/advanced-gis-map";
import {
  managedLayers,
  type ManagedMapLayer,
} from "@/components/maps/map-legend";
import {
  LayerManager,
  updateLayerVisibility,
  type MapLayerOpacity,
  type MapLayerVisibility,
} from "@/components/maps/layer-manager";
import { api, isOptionalDatabaseUnavailable } from "@/lib/api";
import {
  boundsForGeometry,
  csvExportContent,
  downloadRasterFile,
  downloadTextFile,
  geoJsonExportPayload,
} from "@/lib/export";
import {
  formatArea,
  formatDate,
  formatNumber,
  formatPercent,
  formatTemperature,
} from "@/lib/format";
import { wardDisplayName, wardIdentifier } from "@/lib/wards";
import { useRemote } from "@/hooks/use-remote";
import type {
  DatabaseHeatStatistic,
  DatabaseSusceptibility,
  GeoFeatureCollection,
  HotspotInfo,
  WardRecommendationStatistic,
  WardStatistic,
} from "@/types/api";

type ExportAction = "recommendations" | "wards" | "raster" | "csv";
type RasterMapLayer = "lst" | "intensity" | "hotspots" | "land_cover" | "susceptibility";

const initialVisibility: MapLayerVisibility = {
  lst: true,
  intensity: false,
  hotspots: false,
  land_cover: false,
  susceptibility: false,
  recommendations: false,
  wards: true,
};

const initialOpacity: MapLayerOpacity = {
  lst: 0.78,
  intensity: 0.86,
  hotspots: 0.86,
  land_cover: 0.86,
  susceptibility: 0.86,
  recommendations: 0.75,
  wards: 1,
};

const classNames: Record<number, string> = {
  1: "Built-up",
  2: "Vegetation",
  3: "Water",
  4: "Bare land",
  5: "Agricultural land",
};

const intensityNames: Record<number, string> = {
  1: "Very low relative intensity",
  2: "Low relative intensity",
  3: "Moderate relative intensity",
  4: "High relative intensity",
  5: "Very high relative intensity",
};

const susceptibilityNames: Record<number, string> = {
  1: "Very Low",
  2: "Low",
  3: "Moderate",
  4: "High",
  5: "Very High",
};

function propertiesOfWard(
  collection: GeoFeatureCollection | null,
  wardId: string,
): Record<string, unknown> | null {
  const feature = collection?.features.find(
    (item) => wardIdentifier(item.properties) === wardId,
  );
  return feature?.properties ?? null;
}

function nullableText(value: unknown): string {
  return typeof value === "string" && value.length > 0 ? value : "Unavailable";
}

function rasterValueText(inspection: RasterInspection): string {
  if (inspection.layer === "lst") return formatTemperature(inspection.value);
  if (inspection.layer === "hotspots") {
    return inspection.value === 1 ? "Scene-relative hotspot" : "No hotspot";
  }
  if (inspection.layer === "intensity") {
    return intensityNames[inspection.value] ?? `Category ${inspection.value}`;
  }
  if (inspection.layer === "land_cover") {
    return classNames[inspection.value] ?? `Class ${inspection.value}`;
  }
  return susceptibilityNames[inspection.value] ?? `Class ${inspection.value}`;
}

function WardMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-slate-100 py-2 last:border-0">
      <dt className="text-xs leading-5 text-slate-500">{label}</dt>
      <dd className="text-right text-sm font-medium text-slate-800">{value}</dd>
    </div>
  );
}

function SceneMetrics({
  label,
  scene,
}: {
  label: string;
  scene: HotspotInfo | undefined;
}) {
  if (!scene) {
    return (
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
        <p className="mt-2 text-sm text-slate-400">Scene statistics unavailable.</p>
      </div>
    );
  }
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label} · {formatDate(scene.acquisition_date)}
      </p>
      <dl className="mt-2">
        <WardMetric label="Mean scene LST" value={formatTemperature(scene.mean_lst_c)} />
        <WardMetric
          label="Scene hotspot threshold"
          value={formatTemperature(scene.hotspot_threshold_c)}
        />
        <WardMetric label="Scene hotspot area" value={formatArea(scene.hotspot_area_km2)} />
        <WardMetric label="Hotspot share of valid pixels" value={formatPercent(scene.hotspot_percent_of_valid_pixels)} />
        <WardMetric label="Valid GHMC pixel centres" value={formatPercent(scene.valid_percent_of_ghmc_pixel_centers)} />
      </dl>
    </div>
  );
}

function WardComparison({
  first,
  second,
  firstRecommendations,
  secondRecommendations,
}: {
  first: WardStatistic;
  second: WardStatistic;
  firstRecommendations?: WardRecommendationStatistic;
  secondRecommendations?: WardRecommendationStatistic;
}) {
  const highArea = (row: WardStatistic) =>
    row.class_areas_km2.High !== undefined &&
    row.class_areas_km2["Very High"] !== undefined
      ? row.class_areas_km2.High + row.class_areas_km2["Very High"]
      : null;
  const metrics: Array<[string, string, string]> = [
    ["Mean susceptibility score", formatNumber(first.mean_susceptibility_score, 3), formatNumber(second.mean_susceptibility_score, 3)],
    ["High + very high assessed area", formatArea(highArea(first)), formatArea(highArea(second))],
    ["Assessed coverage", formatPercent(first.coverage_percent_of_ward_polygon_area), formatPercent(second.coverage_percent_of_ward_polygon_area)],
    ["Cooling priority", nullableText(firstRecommendations?.priority_level), nullableText(secondRecommendations?.priority_level)],
    ["Recommendation area", formatArea(firstRecommendations?.estimated_intervention_area_km2 ?? null), formatArea(secondRecommendations?.estimated_intervention_area_km2 ?? null)],
  ];
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full min-w-[440px] text-left text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>
            <th className="px-3 py-2">Measure</th>
            <th className="px-3 py-2">{first.ward_name}</th>
            <th className="px-3 py-2">{second.ward_name}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {metrics.map(([label, firstValue, secondValue]) => (
            <tr key={label}>
              <th className="px-3 py-2 font-medium text-slate-600">{label}</th>
              <td className="px-3 py-2 text-slate-800">{firstValue}</td>
              <td className="px-3 py-2 text-slate-800">{secondValue}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs leading-5 text-slate-500">
        Comparison uses only existing ward summaries. Different assessed coverage and missing database fields are retained; values are not extrapolated.
      </p>
    </div>
  );
}

function formatDifference(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return "Unavailable";
  const formatted = formatNumber(Math.abs(value), 2);
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${formatted} ${unit}`;
}

export default function HeatMapPage() {
  const loadAcquisitions = useCallback(
    (signal: AbortSignal) => api.acquisitions(signal),
    [],
  );
  const acquisitionState = useRemote(loadAcquisitions);
  const landsatDates = useMemo(
    () =>
      (acquisitionState.data ?? [])
        .filter((acquisition) =>
          acquisition.available_products.includes("land_surface_temperature"),
        )
        .map((acquisition) => acquisition.acquisition_date)
        .sort(),
    [acquisitionState.data],
  );
  const [chosenDate, setChosenDate] = useState("");
  const date = landsatDates.includes(chosenDate)
    ? chosenDate
    : (landsatDates.at(-1) ?? "");
  const [comparisonDateChoice, setComparisonDateChoice] = useState("");
  const comparisonDate =
    comparisonDateChoice !== date && landsatDates.includes(comparisonDateChoice)
      ? comparisonDateChoice
      : (landsatDates.find((item) => item !== date) ?? "");
  const [compareScenes, setCompareScenes] = useState(false);
  const [comparisonOpacity, setComparisonOpacity] = useState(0.45);

  const [visibility, setVisibility] = useState(initialVisibility);
  const [opacity, setOpacity] = useState(initialOpacity);
  const updateVisibility = useCallback(
    (layer: ManagedMapLayer, visible: boolean) =>
      setVisibility((current) => updateLayerVisibility(current, layer, visible)),
    [],
  );
  const updateOpacity = useCallback((layer: ManagedMapLayer, value: number) => {
    setOpacity((current) => ({ ...current, [layer]: value }));
  }, []);

  const loadBoundaries = useCallback(
    (signal: AbortSignal) => api.wardBoundaries(signal),
    [],
  );
  const boundaryState = useRemote(loadBoundaries);
  const loadWardStatistics = useCallback(
    (signal: AbortSignal) => api.wardStatistics(undefined, signal),
    [],
  );
  const wardStatisticsState = useRemote(loadWardStatistics);
  const loadRecommendationStatistics = useCallback(
    (signal: AbortSignal) => api.wardRecommendationStatistics(undefined, signal),
    [],
  );
  const wardRecommendationState = useRemote(loadRecommendationStatistics);

  const dateKey = landsatDates.join("|");
  const loadScenes = useCallback(
    (signal: AbortSignal) =>
      dateKey
        ? Promise.all(
            dateKey.split("|").map((sceneDate) => api.hotspotInfo(sceneDate, signal)),
          )
        : Promise.resolve([] as HotspotInfo[]),
    [dateKey],
  );
  const sceneState = useRemote(loadScenes, landsatDates.length > 0);

  const [selectedWardId, setSelectedWardId] = useState<string | null>(null);
  const [selectedWardProperties, setSelectedWardProperties] =
    useState<Record<string, unknown> | null>(null);
  const [wardSearch, setWardSearch] = useState("");
  const [comparisonWardId, setComparisonWardId] = useState("");
  const [focusToken, setFocusToken] = useState(0);
  const [visibleBounds, setVisibleBounds] = useState<{
    west: number;
    south: number;
    east: number;
    north: number;
  } | null>(null);
  const [rasterInspection, setRasterInspection] = useState<RasterInspection | null>(null);
  const [selectedRecommendation, setSelectedRecommendation] =
    useState<Record<string, unknown> | null>(null);
  const [layerStatuses, setLayerStatuses] = useState<
    Partial<Record<RasterStatusKey, { loading: boolean; error: string | null }>>
  >({});
  const [exportLayer, setExportLayer] = useState<RasterMapLayer>("lst");
  const [exportAction, setExportAction] = useState<ExportAction | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const loadWardDetail = useCallback(
    async (signal: AbortSignal) => {
      if (!selectedWardId) return null;
      let susceptibility: DatabaseSusceptibility | null = null;
      let heat: DatabaseHeatStatistic[] = [];
      try {
        susceptibility = (
          await api.databaseSusceptibility(undefined, selectedWardId, signal)
        ).items[0] ?? null;
      } catch (error) {
        if (!isOptionalDatabaseUnavailable(error)) throw error;
      }
      try {
        heat = (
          await api.databaseHeatStatistics(selectedWardId, undefined, signal)
        ).items;
      } catch (error) {
        if (!isOptionalDatabaseUnavailable(error)) throw error;
      }
      return { susceptibility, heat };
    },
    [selectedWardId],
  );
  const selectedWardDetailState = useRemote(loadWardDetail, selectedWardId !== null);

  const selectedWardStatistics = useMemo(
    () =>
      wardStatisticsState.data?.wards.find(
        (ward) => ward.ward_id === selectedWardId,
      ),
    [selectedWardId, wardStatisticsState.data],
  );
  const selectedWardRecommendations = useMemo(
    () =>
      wardRecommendationState.data?.wards.find(
        (ward) => ward.ward_id === selectedWardId,
      ),
    [selectedWardId, wardRecommendationState.data],
  );
  const selectedBoundaryProperties =
    selectedWardProperties ??
    (selectedWardId
      ? propertiesOfWard(boundaryState.data, selectedWardId)
      : null);
  const selectedWardName =
    wardDisplayName(selectedBoundaryProperties) ??
    selectedWardStatistics?.ward_name ??
    selectedWardRecommendations?.ward_name ??
    selectedWardId ??
    "No ward selected";
  const selectedBoundaryFeature = useMemo(
    () =>
      boundaryState.data?.features.find(
        (feature) => wardIdentifier(feature.properties) === selectedWardId,
      ),
    [boundaryState.data, selectedWardId],
  );
  const comparisonWard = wardStatisticsState.data?.wards.find(
    (ward) => ward.ward_id === comparisonWardId,
  );
  const comparisonWardRecommendations = wardRecommendationState.data?.wards.find(
    (ward) => ward.ward_id === comparisonWardId,
  );
  const selectedScene = sceneState.data?.find(
    (scene) => scene.acquisition_date === date,
  );
  const comparisonScene = sceneState.data?.find(
    (scene) => scene.acquisition_date === comparisonDate,
  );
  const selectedWardHeat = selectedWardDetailState.data?.heat.find(
    (item) => item.acquisition_date === date,
  );
  const meanLstDifference =
    selectedScene && comparisonScene
      ? selectedScene.mean_lst_c - comparisonScene.mean_lst_c
      : null;
  const hotspotAreaDifference =
    selectedScene && comparisonScene
      ? selectedScene.hotspot_area_km2 - comparisonScene.hotspot_area_km2
      : null;

  const filteredWardFeatures = useMemo(() => {
    const query = wardSearch.trim().toLocaleLowerCase();
    if (!query) return [];
    return (boundaryState.data?.features ?? [])
      .filter((feature) => {
        const properties = feature.properties ?? {};
        return [wardDisplayName(properties), wardIdentifier(properties)].some(
          (value) => value?.toLocaleLowerCase().includes(query),
        );
      })
      .slice(0, 8);
  }, [boundaryState.data, wardSearch]);

  const handleWardSelect = useCallback(
    (properties: Record<string, unknown> | null) => {
      const wardId = wardIdentifier(properties);
      setSelectedWardProperties(properties);
      setSelectedWardId(wardId);
      setSelectedRecommendation(null);
      setRasterInspection(null);
      setWardSearch("");
    },
    [],
  );
  const handleRecommendationSelect = useCallback(
    (properties: Record<string, unknown>) => {
      setSelectedWardProperties(null);
      setSelectedWardId(null);
      setSelectedRecommendation(properties);
      setRasterInspection(null);
    },
    [],
  );
  const handleRasterIdentify = useCallback(
    (inspection: RasterInspection | null) => {
      setRasterInspection(inspection);
      if (inspection) {
        setSelectedWardProperties(null);
        setSelectedWardId(null);
        setSelectedRecommendation(null);
      }
    },
    [],
  );
  const handleLayerStatus = useCallback(
    (layer: RasterStatusKey, status: { loading: boolean; error: string | null }) =>
      setLayerStatuses((current) => ({ ...current, [layer]: status })),
    [],
  );
  const runExport = useCallback(
    async (action: ExportAction, run: () => Promise<void>) => {
      setExportAction(action);
      setExportError(null);
      try {
        await run();
      } catch (error) {
        setExportError(
          error instanceof Error ? error.message : "The requested export failed.",
        );
      } finally {
        setExportAction(null);
      }
    },
    [],
  );

  const exportRecommendations = () =>
    runExport("recommendations", async () => {
      const collection = await api.coolingRecommendations();
      const visibleFeatures = visibleBounds
        ? collection.features.filter((feature) => {
            const featureBounds = boundsForGeometry(feature.geometry);
            return (
              featureBounds !== null &&
              featureBounds.west <= visibleBounds.east &&
              featureBounds.east >= visibleBounds.west &&
              featureBounds.south <= visibleBounds.north &&
              featureBounds.north >= visibleBounds.south
            );
          })
        : collection.features;
      const payload = geoJsonExportPayload(
        { ...collection, features: visibleFeatures },
        {
        name: "GREEN SHIELD cooling recommendation screening",
        description:
          "Existing recommendation features whose bounding boxes overlap the current visible map extent; footprints are not confirmed available land parcels.",
        coordinateReferenceSystem: "EPSG:4326",
        },
      );
      downloadTextFile(
        JSON.stringify(payload, null, 2),
        "greenshield_cooling_recommendations.geojson",
        "application/geo+json",
      );
    });

  const exportWardBoundaries = () =>
    runExport("wards", async () => {
      const collection = await api.wardBoundaries();
      const payload = geoJsonExportPayload(collection, {
        name: "GHMC ward boundaries",
        description: "Existing source ward boundary features used by GREEN SHIELD.",
        coordinateReferenceSystem: "EPSG:4326",
      });
      downloadTextFile(
        JSON.stringify(payload, null, 2),
        "greenshield_ghmc_ward_boundaries.geojson",
        "application/geo+json",
      );
    });

  const exportRaster = () =>
    runExport("raster", async () => {
      const selectedBounds =
        boundsForGeometry(
          (selectedBoundaryFeature as Feature<Geometry> | undefined)?.geometry ?? null,
        ) ?? visibleBounds;
      if (!selectedBounds) {
        throw new Error("Wait for a map extent or select a ward before exporting a raster.");
      }
      const raster = await api.rasterWindow(exportLayer, date, selectedBounds);
      const areaName = selectedWardId ? `ward_${selectedWardId}` : "visible_extent";
      downloadRasterFile(
        raster.data,
        `greenshield_${exportLayer}_${date}_${areaName}.tif`,
      );
    });

  const exportWardStatistics = () =>
    runExport("csv", async () => {
      if (!selectedWardId) throw new Error("Select a ward before exporting its statistics.");
      if (selectedWardDetailState.loading) {
        throw new Error("Wait for the selected ward’s available database fields to finish loading.");
      }
      const stat = selectedWardStatistics;
      const recommendation = selectedWardRecommendations;
      const properties = selectedBoundaryProperties;
      const databaseHeat = selectedWardHeat;
      const databaseSusceptibility = selectedWardDetailState.data?.susceptibility;
      const safeWardId = selectedWardId.replace(/[^A-Za-z0-9._-]/g, "_");
      const row = {
        ward_id: selectedWardId,
        ward_name: selectedWardName,
        boundary_area_km2:
          typeof properties?.area_km2 === "number" ? properties.area_km2 : null,
        susceptibility_category:
          databaseSusceptibility?.susceptibility_category ?? null,
        susceptibility_category_basis:
          databaseSusceptibility?.category_basis ?? null,
        susceptibility_score:
          databaseSusceptibility?.susceptibility_score ??
          stat?.mean_susceptibility_score ??
          null,
        mean_susceptibility_score: stat?.mean_susceptibility_score ?? null,
        median_susceptibility_score: stat?.median_susceptibility_score ?? null,
        assessed_area_km2: stat?.assessed_area_km2 ?? null,
        rasterized_ward_area_km2: stat?.rasterized_ward_area_km2 ?? null,
        valid_pixel_count: stat?.valid_pixel_count ?? null,
        coverage_percent_of_ward: stat?.coverage_percent_of_ward_polygon_area ?? null,
        very_low_area_km2: stat?.class_areas_km2["Very Low"] ?? null,
        low_area_km2: stat?.class_areas_km2.Low ?? null,
        moderate_area_km2: stat?.class_areas_km2.Moderate ?? null,
        high_area_km2: stat?.class_areas_km2.High ?? null,
        very_high_area_km2: stat?.class_areas_km2["Very High"] ?? null,
        mean_lst_c: databaseHeat?.mean_lst ?? null,
        min_lst_c: databaseHeat?.min_lst ?? null,
        max_lst_c: databaseHeat?.max_lst ?? null,
        hotspot_area_km2: databaseHeat?.hotspot_area_km2 ?? null,
        heat_statistics_acquisition_date:
          databaseHeat?.acquisition_date ?? null,
        cooling_priority: recommendation?.priority_level ?? null,
        recommended_interventions:
          recommendation?.recommended_interventions.join("; ") ?? null,
        screened_intervention_area_km2:
          recommendation?.estimated_intervention_area_km2 ?? null,
        intervention_area_qualification:
          recommendation?.area_qualification ?? null,
      };
      const csv = csvExportContent([row], {
        name: `GREEN SHIELD ward summary: ${selectedWardName}`,
        description:
          "Existing file-backed ward susceptibility/recommendation summaries and database heat statistics where available. Blank fields mean unavailable; no values are inferred.",
        coordinateReferenceSystem:
          "Ward boundary EPSG:4326; raster-derived statistics EPSG:32644",
      });
      downloadTextFile(csv, `greenshield_ward_${safeWardId}_statistics.csv`, "text/csv");
    });

  const sceneInfoByDate = new Map(
    (acquisitionState.data ?? []).map((item) => [item.acquisition_date, item]),
  );
  const selectedAcquisition = sceneInfoByDate.get(date);
  const comparisonAcquisition = sceneInfoByDate.get(comparisonDate);
  const layerLabel = (layer: RasterMapLayer | "lst_comparison") =>
    layer === "lst_comparison"
      ? "Comparison LST"
      :
    managedLayers.find((item) => item.id === layer)?.label ?? layer;
  const isLayerVisible = (layer: string) =>
    layer === "lst_comparison"
      ? compareScenes && visibility.lst
      : visibility[layer as ManagedMapLayer];

  if (acquisitionState.loading) {
    return (
      <Panel>
        <LoadingState label="Loading available satellite acquisition dates…" />
      </Panel>
    );
  }

  return (
    <div>
      <PageHeader
        title="Interactive heat map"
        description="Explore existing GHMC raster products and ward features. Raster requests are limited to the visible map extent."
        action={
          date ? (
            <span className="status-pill status-neutral">Scene {formatDate(date)}</span>
          ) : null
        }
      />

      {acquisitionState.error ? <ErrorState message={acquisitionState.error} /> : null}
      {landsatDates.length === 0 ? (
        <Panel>
          <p className="text-sm text-slate-600">
            Landsat temperature products are not available from the API.
          </p>
        </Panel>
      ) : (
        <>
          <div className="mb-5 grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(300px,0.7fr)]">
            <Panel
              title="Observation dates"
              description="Use actual Landsat acquisition dates; this project currently has four observations in a limited period."
            >
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs font-semibold text-slate-600">
                  Selected scene
                  <select
                    aria-label="Selected Landsat acquisition date"
                    className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700"
                    onChange={(event) => {
                      setChosenDate(event.currentTarget.value);
                      if (event.currentTarget.value === comparisonDate) {
                        setComparisonDateChoice(
                          landsatDates.find((item) => item !== event.currentTarget.value) ?? "",
                        );
                      }
                    }}
                    value={date}
                  >
                    {landsatDates.map((item) => (
                      <option key={item} value={item}>
                        {formatDate(item)} · {sceneInfoByDate.get(item)?.satellite ?? "Landsat"}
                      </option>
                    ))}
                  </select>
                </label>
                <div>
                  <label className="block text-xs font-semibold text-slate-600">
                    Compare scene
                    <select
                      aria-label="Comparison Landsat acquisition date"
                      className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700"
                      onChange={(event) => setComparisonDateChoice(event.currentTarget.value)}
                      value={comparisonDate}
                    >
                      {landsatDates
                        .filter((item) => item !== date)
                        .map((item) => (
                          <option key={item} value={item}>
                            {formatDate(item)} · {sceneInfoByDate.get(item)?.satellite ?? "Landsat"}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
                    <input
                      checked={compareScenes}
                      disabled={landsatDates.length < 2}
                      onChange={(event) => setCompareScenes(event.currentTarget.checked)}
                      type="checkbox"
                    />
                    Overlay comparison LST on the map
                  </label>
                  {compareScenes ? (
                    <label className="mt-2 flex items-center gap-3 text-xs text-slate-600">
                      Comparison opacity
                      <input
                        aria-label="Comparison layer opacity"
                        className="min-w-0 flex-1 accent-emerald-800"
                        max={100}
                        min={0}
                        onChange={(event) =>
                          setComparisonOpacity(Number(event.currentTarget.value) / 100)
                        }
                        step={5}
                        type="range"
                        value={Math.round(comparisonOpacity * 100)}
                      />
                      <span className="w-9 text-right tabular-nums">
                        {Math.round(comparisonOpacity * 100)}%
                      </span>
                    </label>
                  ) : null}
                </div>
              </div>
              {selectedAcquisition ? (
                <p className="mt-3 text-xs leading-5 text-slate-500">
                  {selectedAcquisition.satellite} · {selectedAcquisition.scene_id} · products:{" "}
                  {selectedAcquisition.available_products.join(", ")}
                </p>
              ) : null}
              {comparisonAcquisition ? (
                <p className="mt-1 text-xs leading-5 text-slate-500">
                  Comparison: {comparisonAcquisition.satellite} · {comparisonAcquisition.scene_id} ·{" "}
                  {comparisonAcquisition.available_products.join(", ")}
                </p>
              ) : null}
            </Panel>
            <Panel
              title="Search a GHMC ward"
              description="Search by the source ward name or identifier, then select a result to zoom."
            >
              <label className="sr-only" htmlFor="ward-search">
                Search GHMC ward by name or identifier
              </label>
              <input
                autoComplete="off"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-emerald-600"
                id="ward-search"
                onChange={(event) => setWardSearch(event.currentTarget.value)}
                placeholder="Ward name or ID"
                value={wardSearch}
              />
              {boundaryState.loading ? (
                <p className="mt-2 text-xs text-slate-500">Loading source GHMC ward boundaries…</p>
              ) : null}
              {boundaryState.error ? (
                <p className="mt-2 text-xs text-rose-700">Ward search unavailable: {boundaryState.error}</p>
              ) : null}
              {filteredWardFeatures.length > 0 ? (
                <ul className="mt-2 max-h-44 overflow-auto rounded-lg border border-slate-100 bg-white">
                  {filteredWardFeatures.map((feature, index) => {
                    const properties = feature.properties ?? {};
                    const wardId = wardIdentifier(properties) ?? `ward-${index}`;
                    return (
                      <li key={wardId}>
                        <button
                          className="w-full px-3 py-2 text-left hover:bg-emerald-50"
                          onClick={() =>
                            handleWardSelect(properties as Record<string, unknown>)
                          }
                          type="button"
                        >
                          <span className="block text-sm font-medium text-slate-800">
                            {wardDisplayName(properties) ?? "Ward name unavailable"}
                          </span>
                          <span className="text-xs text-slate-500">{wardId}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : null}
              {selectedWardId ? (
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    className="rounded-lg bg-emerald-800 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-900"
                    onClick={() => setFocusToken((value) => value + 1)}
                    type="button"
                  >
                    Zoom to selected ward
                  </button>
                  <button
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    onClick={() => handleWardSelect(null)}
                    type="button"
                  >
                    Clear selection
                  </button>
                </div>
              ) : null}
            </Panel>
          </div>

          <div className="grid gap-5 2xl:grid-cols-[minmax(0,1.8fr)_minmax(340px,0.72fr)]">
            <div className="space-y-5">
              <Panel
                className="p-3 sm:p-4"
                title="GHMC GIS explorer"
                description="Layer positions remain fixed while toggling. Click a ward for its available source statistics, or click a raster pixel for its stored class/value."
              >
                <AdvancedGisMap
                  comparisonDate={compareScenes ? comparisonDate : undefined}
                  comparisonOpacity={comparisonOpacity}
                  date={date}
                  focusToken={focusToken}
                  onBoundsChange={setVisibleBounds}
                  onLayerStatus={handleLayerStatus}
                  onRasterIdentify={handleRasterIdentify}
                  onRecommendationSelect={handleRecommendationSelect}
                  onWardSelect={handleWardSelect}
                  opacity={opacity}
                  resetToken={0}
                  selectedWardId={selectedWardId}
                  visibility={visibility}
                  wards={boundaryState.data}
                />
              </Panel>
              <Panel title="Visible layer status" description="Raster layers report independently; failed or missing coverage is not interpolated.">
                {Object.entries(layerStatuses).filter(([layer]) => isLayerVisible(layer)).length === 0 ? (
                  <p className="text-xs text-slate-500">Enable a raster layer to load its visible window.</p>
                ) : (
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {Object.entries(layerStatuses)
                      .filter(([layer]) => isLayerVisible(layer))
                      .map(([layer, status]) => (
                        <li className="rounded-lg bg-slate-50 px-3 py-2 text-xs" key={layer}>
                          <span className="font-semibold text-slate-700">
                            {layerLabel(layer as RasterMapLayer | "lst_comparison")}
                          </span>
                          <span className={status.error ? "ml-2 text-rose-700" : "ml-2 text-slate-500"}>
                            {status.error
                              ? `Error: ${status.error}`
                              : status.loading
                                ? "Loading visible window…"
                                : "Available for current extent"}
                          </span>
                        </li>
                      ))}
                  </ul>
                )}
              </Panel>
              <Caveat>
                Land surface temperature is not atmospheric air temperature. Only four Landsat observations over a limited period are available; scene differences are not long-term climate trends. LST colour stretches are window-relative, so compare the actual scene statistics rather than colours alone. Hotspots are scene-relative and shown as raster pixels; no vector hotspot features are provided.
              </Caveat>
            </div>

            <div className="space-y-5">
              <LayerManager
                onOpacityChange={updateOpacity}
                onVisibilityChange={updateVisibility}
                opacity={opacity}
                visibility={visibility}
              />

              <Panel
                title="Scene comparison"
                description="Precomputed statistics for the two selected satellite observations."
              >
                {sceneState.loading ? (
                  <LoadingState label="Loading scene-specific heat and hotspot statistics…" />
                ) : sceneState.error ? (
                  <ErrorState message={sceneState.error} />
                ) : (
                  <div className="grid gap-5 sm:grid-cols-2 2xl:grid-cols-1">
                    <SceneMetrics label="Selected scene" scene={selectedScene} />
                    <SceneMetrics
                      label="Comparison scene"
                      scene={comparisonScene}
                    />
                  </div>
                )}
                {selectedScene && comparisonScene ? (
                  <dl className="mt-4 border-t border-slate-100 pt-3">
                    <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Selected minus comparison scene
                    </p>
                    <WardMetric
                      label="Mean scene LST difference"
                      value={formatDifference(meanLstDifference, "°C")}
                    />
                    <WardMetric
                      label="Hotspot area difference"
                      value={formatDifference(hotspotAreaDifference, "km²")}
                    />
                  </dl>
                ) : null}
                <p className="mt-3 text-xs leading-5 text-slate-500">
                  Map overlay comparison uses the same visible extent, but each LST layer’s color stretch is calculated from its own valid window.
                </p>
              </Panel>

              <Panel
                title="Selected map feature"
                description="Values are shown only when returned by the existing source products."
              >
                {selectedWardId ? (
                  <>
                    <div className="mb-3 flex items-start justify-between gap-3">
                      <div>
                        <p className="text-sm font-semibold text-slate-800">{selectedWardName}</p>
                        <p className="text-xs text-slate-500">Ward ID: {selectedWardId}</p>
                      </div>
                      <button
                        aria-label="Clear selected ward"
                        className="rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
                        onClick={() => handleWardSelect(null)}
                        type="button"
                      >
                        Clear
                      </button>
                    </div>
                    {selectedWardDetailState.loading ? (
                      <LoadingState label="Loading optional PostGIS ward detail…" />
                    ) : null}
                    {selectedWardDetailState.error ? (
                      <p className="mb-2 text-xs text-rose-700">{selectedWardDetailState.error}</p>
                    ) : null}
                    <dl>
                      <WardMetric
                        label="Susceptibility category (database)"
                        value={nullableText(selectedWardDetailState.data?.susceptibility?.susceptibility_category)}
                      />
                      <WardMetric
                        label="Category basis"
                        value={nullableText(selectedWardDetailState.data?.susceptibility?.category_basis)}
                      />
                      <WardMetric
                        label="Mean susceptibility score"
                        value={formatNumber(selectedWardStatistics?.mean_susceptibility_score, 3)}
                      />
                      <WardMetric
                        label="Ward area"
                        value={formatArea(
                          typeof selectedBoundaryProperties?.area_km2 === "number"
                            ? selectedBoundaryProperties.area_km2
                            : null,
                        )}
                      />
                      <WardMetric
                        label={`Mean LST on ${formatDate(date)}`}
                        value={formatTemperature(selectedWardHeat?.mean_lst ?? null)}
                      />
                      <WardMetric
                        label="Minimum ward LST"
                        value={formatTemperature(selectedWardHeat?.min_lst ?? null)}
                      />
                      <WardMetric
                        label="Maximum ward LST"
                        value={formatTemperature(selectedWardHeat?.max_lst ?? null)}
                      />
                      <WardMetric
                        label={`Ward hotspot area on ${formatDate(date)}`}
                        value={formatArea(selectedWardHeat?.hotspot_area_km2 ?? null)}
                      />
                      <WardMetric
                        label="Assessed coverage"
                        value={formatPercent(selectedWardStatistics?.coverage_percent_of_ward_polygon_area)}
                      />
                      <WardMetric
                        label="Cooling priority"
                        value={nullableText(selectedWardRecommendations?.priority_level)}
                      />
                      <WardMetric
                        label="Recommended interventions"
                        value={
                          selectedWardRecommendations?.recommended_interventions.join(", ") ??
                          "Unavailable"
                        }
                      />
                      <WardMetric
                        label="Estimated screened area"
                        value={formatArea(selectedWardRecommendations?.estimated_intervention_area_km2 ?? null)}
                      />
                    </dl>
                    <p className="mt-3 text-xs leading-5 text-slate-500">
                      Ward-specific heat and category values are database-backed and remain unavailable when not ingested. Scene statistics at right are GHMC-wide, not attributed to this ward.
                    </p>
                  </>
                ) : selectedRecommendation ? (
                  <dl>
                    {Object.entries(selectedRecommendation).map(([key, value]) => (
                      <WardMetric
                        key={key}
                        label={key.replaceAll("_", " ")}
                        value={
                          value === null || value === undefined
                            ? "Unavailable"
                            : typeof value === "object"
                              ? JSON.stringify(value)
                              : String(value)
                        }
                      />
                    ))}
                    <p className="mt-3 text-xs leading-5 text-slate-500">
                      Recommendation footprints are screening suggestions, not confirmed available parcels.
                    </p>
                  </dl>
                ) : rasterInspection ? (
                  <dl>
                    <WardMetric label="Raster product" value={layerLabel(rasterInspection.layer)} />
                    <WardMetric label="Observation date" value={formatDate(rasterInspection.date)} />
                    <WardMetric label="Pixel value" value={rasterValueText(rasterInspection)} />
                    <WardMetric
                      label="Map coordinate"
                      value={`${rasterInspection.latitude.toFixed(5)}, ${rasterInspection.longitude.toFixed(5)} · EPSG:4326`}
                    />
                  </dl>
                ) : (
                  <p className="text-sm text-slate-500">
                    Select a ward, recommendation feature, or raster pixel on the map.
                  </p>
                )}
              </Panel>

              <Panel
                title="Compare wards"
                description="Compare existing file-backed susceptibility and recommendation summaries."
              >
                {!selectedWardId ? (
                  <p className="text-sm text-slate-500">Select a ward to enable comparison.</p>
                ) : wardStatisticsState.loading || wardRecommendationState.loading ? (
                  <LoadingState label="Loading existing ward summary tables…" />
                ) : wardStatisticsState.error ? (
                  <ErrorState message={wardStatisticsState.error} />
                ) : (
                  <>
                    <label className="block text-xs font-semibold text-slate-600">
                      Compare {selectedWardName} with
                      <select
                        aria-label="Compare selected ward with another ward"
                        className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700"
                        onChange={(event) => setComparisonWardId(event.currentTarget.value)}
                        value={comparisonWardId}
                      >
                        <option value="">Select a ward</option>
                        {(wardStatisticsState.data?.wards ?? [])
                          .filter((ward) => ward.ward_id !== selectedWardId)
                          .map((ward) => (
                            <option key={ward.ward_id} value={ward.ward_id}>
                              {ward.ward_name} · {ward.ward_id}
                            </option>
                          ))}
                      </select>
                    </label>
                    {comparisonWard && selectedWardStatistics ? (
                      <WardComparison
                        first={selectedWardStatistics}
                        second={comparisonWard}
                        firstRecommendations={selectedWardRecommendations}
                        secondRecommendations={comparisonWardRecommendations}
                      />
                    ) : null}
                  </>
                )}
              </Panel>

              <Panel
                title="Export map data"
                description="Every export retains its source CRS or includes the CRS and description in metadata."
              >
                <div className="space-y-3">
                  <ExportButton
                    busy={exportAction === "recommendations"}
                    description="Existing screened recommendation features; GeoJSON coordinates are EPSG:4326."
                    disabled={exportAction !== null}
                    label="Download visible recommendation GeoJSON"
                    onClick={exportRecommendations}
                  />
                  <ExportButton
                    busy={exportAction === "wards"}
                    description="Source ward boundary geometry; GeoJSON coordinates are EPSG:4326."
                    disabled={exportAction !== null}
                    label="Download GHMC ward boundaries"
                    onClick={exportWardBoundaries}
                  />
                  <div className="rounded-lg border border-slate-100 p-3">
                    <label className="block text-xs font-semibold text-slate-600">
                      Raster product
                      <select
                        aria-label="Raster export product"
                        className="mt-1 w-full rounded-md border border-slate-200 bg-white px-2 py-2 text-xs"
                        onChange={(event) =>
                          setExportLayer(event.currentTarget.value as RasterMapLayer)
                        }
                        value={exportLayer}
                      >
                        {(
                          ["lst", "intensity", "hotspots", "land_cover", "susceptibility"] as const
                        ).map((item) => (
                          <option key={item} value={item}>
                            {layerLabel(item)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <p className="mt-2 text-xs leading-5 text-slate-500">
                      Downloads a GeoTIFF for the selected ward’s bounding rectangle, or the visible map extent. GeoTIFF CRS, transform, NoData and source metadata are preserved; the rectangle is not clipped to the ward polygon.
                    </p>
                    <button
                      className="mt-2 w-full rounded-lg bg-emerald-800 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-900 disabled:opacity-50"
                      disabled={exportAction !== null}
                      onClick={exportRaster}
                      type="button"
                    >
                      {exportAction === "raster" ? "Preparing raster…" : "Download bounded GeoTIFF"}
                    </button>
                  </div>
                  <ExportButton
                    busy={exportAction === "csv"}
                    description="Selected ward summary; blank fields identify unavailable inputs."
                    label="Export selected ward statistics as CSV"
                    onClick={exportWardStatistics}
                    disabled={!selectedWardId || exportAction !== null}
                  />
                  {exportError ? (
                    <p className="text-xs text-rose-700" role="alert">
                      Export failed: {exportError}
                    </p>
                  ) : null}
                </div>
              </Panel>
            </div>
          </div>

          <Caveat title="Interpretation and coverage">
            Susceptibility is a spatial screening indicator, not a validated human heat-risk prediction. Cooling recommendations do not confirm site availability, and Phase 9 scenarios do not estimate temperature reductions. Correlation does not prove causation. Areas outside valid source coverage remain unavailable rather than extrapolated.
          </Caveat>
        </>
      )}
    </div>
  );
}

function ExportButton({
  busy,
  description,
  label,
  onClick,
  disabled = false,
}: {
  busy: boolean;
  description: string;
  label: string;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <div className="rounded-lg border border-slate-100 p-3">
      <p className="text-xs leading-5 text-slate-500">{description}</p>
      <button
        className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
        disabled={busy || disabled}
        onClick={onClick}
        type="button"
      >
        {busy ? "Preparing export…" : label}
      </button>
    </div>
  );
}
