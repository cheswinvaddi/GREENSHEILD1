"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import {
  Activity,
  CalendarDays,
  Flame,
  Leaf,
  MapPinned,
} from "lucide-react";
import { DistributionChart, TrendChart } from "@/components/charts/distribution-chart";
import { GeoMap } from "@/components/maps/map-client";
import { MapLegend } from "@/components/maps/map-legend";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { StatCard } from "@/components/ui/stat-card";
import { useRemote } from "@/hooks/use-remote";
import { api } from "@/lib/api";
import { formatArea, formatDate, formatNumber, formatPercent } from "@/lib/format";
import type { HotspotInfo } from "@/types/api";

const landCoverColors: Record<string, string> = {
  "Built-up": "#d95757",
  Vegetation: "#308767",
  Water: "#38a7d6",
  "Bare land": "#d8a34c",
  "Agricultural land": "#78a849",
};

const susceptibilityColors: Record<string, string> = {
  "Very Low": "#17856d",
  Low: "#72b56a",
  Moderate: "#f2d35e",
  High: "#ee964b",
  "Very High": "#c44536",
};

export function DashboardPage() {
  const loadSummary = useCallback((signal: AbortSignal) => api.dashboardSummary(signal), []);
  const loadAcquisitions = useCallback((signal: AbortSignal) => api.acquisitions(signal), []);
  const summaryState = useRemote(loadSummary);
  const acquisitionState = useRemote(loadAcquisitions);
  const [selectedMapDate, setSelectedMapDate] = useState("");
  const landsatDates = useMemo(
    () =>
      (acquisitionState.data ?? [])
        .filter((acquisition) =>
          acquisition.available_products.includes("land_surface_temperature"),
        )
        .map((acquisition) => acquisition.acquisition_date),
    [acquisitionState.data],
  );
  const dateKey = landsatDates.join("|");
  const previewDate = landsatDates.includes(selectedMapDate)
    ? selectedMapDate
    : (landsatDates.at(-1) ?? "");
  const loadScenes = useCallback(async (signal: AbortSignal): Promise<HotspotInfo[]> => {
    if (!dateKey) return [];
    return Promise.all(
      dateKey.split("|").map((date) => api.hotspotInfo(date, signal)),
    );
  }, [dateKey]);
  const sceneState = useRemote(loadScenes, !acquisitionState.loading);

  const summary = summaryState.data;
  const sceneRows = (sceneState.data ?? []).map((scene: HotspotInfo) => ({
    date: formatDate(scene.acquisition_date),
    value: scene.mean_lst_c,
  }));
  const hotspotRows = (sceneState.data ?? []).map((scene) => ({
    date: formatDate(scene.acquisition_date),
    value: scene.hotspot_area_km2,
  }));
  const highSusceptibilityShare =
    summary?.susceptibility_classes
      .filter((item) => item.class_name === "High" || item.class_name === "Very High")
      .reduce((total, item) => total + item.percent_of_assessed_area, 0) ?? null;

  return (
    <div>
      <PageHeader
        title="Urban heat intelligence"
        description="A clear view of satellite-derived land surface heat, mapped land cover and spatial screening outputs across the Greater Hyderabad Municipal Corporation area."
        action={
          <div className="flex items-center gap-2 rounded-xl border border-emerald-100 bg-white px-3 py-2 text-xs font-medium text-emerald-900 shadow-sm">
            <MapPinned aria-hidden className="h-4 w-4" />
            GHMC study area
          </div>
        }
      />

      {summaryState.loading ? (
        <Panel>
          <LoadingState label="Loading project summary from the analysis API…" />
        </Panel>
      ) : summaryState.error ? (
        <ErrorState message={summaryState.error} />
      ) : summary ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              detail={`${formatPercent(summary.ward_boundary_coverage_percent)} boundary coverage in the existing ward dataset`}
              icon={MapPinned}
              label="GHMC wards"
              tone="green"
              value={formatNumber(summary.total_wards, 0)}
            />
            <StatCard
              detail={`${formatPercent(summary.persistent_hotspot_percent_of_study_area)} of study area; persistent in the documented four-date analysis`}
              icon={Flame}
              label="Persistent hotspot area"
              tone="amber"
              value={formatArea(summary.persistent_hotspot_area_km2)}
            />
            <StatCard
              detail={`${formatPercent(highSusceptibilityShare)} of assessed area; ${formatPercent(summary.susceptibility_valid_percent_of_study_area)} of GHMC has valid values`}
              icon={Activity}
              label="High + very high susceptibility"
              tone="blue"
              value={formatArea(summary.high_and_very_high_susceptibility_area_km2)}
            />
            <StatCard
              detail={`Latest satellite acquisition: ${formatDate(summary.latest_satellite_acquisition)}`}
              icon={Leaf}
              label="Cooling recommendation features"
              tone="green"
              value={formatNumber(summary.cooling_recommendation_count, 0)}
            />
          </div>

          <div className="mt-5 grid gap-5 xl:grid-cols-2">
            {sceneState.loading || acquisitionState.loading ? (
              <Panel title="Scene-level heat observations">
                <LoadingState label="Loading available Landsat scene statistics…" />
              </Panel>
            ) : sceneState.error ? (
              <Panel title="Scene-level heat observations">
                <ErrorState message={sceneState.error} />
              </Panel>
            ) : (
              <>
                <TrendChart
                  color="#e57943"
                  data={sceneRows}
                  dataKey="Mean land surface temperature"
                  description="Mean LST over valid GHMC pixel centres for each Landsat acquisition."
                  title="Land surface temperature by scene"
                  unit="°C"
                />
                <TrendChart
                  color="#bf4c42"
                  data={hotspotRows}
                  dataKey="Hotspot area"
                  description="Scene-relative hotspot area from the existing statistical threshold."
                  title="Hotspot area by scene"
                  unit="km²"
                />
              </>
            )}
          </div>

          <div className="mt-5 grid gap-5 xl:grid-cols-2">
            <DistributionChart
              data={summary.land_cover_classes.map((item) => ({
                label: item.class_name,
                area_km2: item.area_km2,
                color: landCoverColors[item.class_name] ?? "#64748b",
              }))}
              description={`${formatPercent(summary.land_cover_mapped_percent_of_study_area)} of GHMC study area mapped; areas use valid classified pixels.`}
              title="Land-cover distribution"
            />
            <DistributionChart
              data={summary.susceptibility_classes.map((item) => ({
                label: item.class_name,
                area_km2: item.area_km2,
                color: susceptibilityColors[item.class_name] ?? "#64748b",
              }))}
              description="Area by the existing weighted-overlay screening classes."
              title="Heat susceptibility distribution"
            />
          </div>

          <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1.7fr)_minmax(280px,0.7fr)]">
            <Panel
              className="p-3 sm:p-4"
              title="GHMC map preview"
              description="Explore existing bounded LST pixels with the source GHMC ward boundary overlay."
            >
              <GeoMap
                date={previewDate}
                height="min(52vh, 500px)"
                layer="lst"
              />
            </Panel>
            <div className="space-y-5">
              <Panel
                title="Observation selector"
                description="Choose one of the actual Landsat acquisitions for this preview."
              >
                {acquisitionState.loading ? (
                  <LoadingState label="Loading available observation dates…" />
                ) : acquisitionState.error ? (
                  <ErrorState message={acquisitionState.error} />
                ) : landsatDates.length === 0 ? (
                  <p className="text-sm text-slate-500">No Landsat LST observations are available.</p>
                ) : (
                  <>
                    <label className="block text-xs font-semibold text-slate-600">
                      Landsat scene
                      <select
                        aria-label="Dashboard map observation date"
                        className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-700"
                        onChange={(event) => setSelectedMapDate(event.currentTarget.value)}
                        value={previewDate}
                      >
                        {landsatDates.map((item) => (
                          <option key={item} value={item}>
                            {formatDate(item)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <p className="mt-3 text-xs leading-5 text-slate-500">
                      The map uses only the visible raster window. Click a ward for its available source attributes.
                    </p>
                  </>
                )}
              </Panel>
              <MapLegend layer="lst" />
            </div>
          </div>

          <div className="mt-5 grid gap-5 lg:grid-cols-[1.4fr_1fr]">
            <Panel
              title="Recent satellite acquisitions"
              description="Processed acquisition dates and product availability returned by the backend."
            >
              {acquisitionState.loading ? (
                <LoadingState label="Loading acquisition catalog…" />
              ) : acquisitionState.error ? (
                <ErrorState message={acquisitionState.error} />
              ) : (acquisitionState.data ?? []).length === 0 ? (
                <p className="text-sm text-slate-500">No acquisition dates are available.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {[...(acquisitionState.data ?? [])]
                    .sort((a, b) => b.acquisition_date.localeCompare(a.acquisition_date))
                    .slice(0, 5)
                    .map((acquisition) => (
                      <li
                        className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
                        key={`${acquisition.acquisition_date}-${acquisition.satellite}`}
                      >
                        <div className="flex items-center gap-3">
                          <span className="rounded-lg bg-slate-100 p-2 text-slate-600">
                            <CalendarDays aria-hidden className="h-4 w-4" />
                          </span>
                          <div>
                            <p className="text-sm font-semibold text-slate-800">
                              {formatDate(acquisition.acquisition_date)}
                            </p>
                            <p className="text-xs text-slate-500">{acquisition.satellite}</p>
                          </div>
                        </div>
                        <span className="max-w-[18rem] text-right text-xs leading-5 text-slate-500">
                          {acquisition.available_products.length > 0
                            ? acquisition.available_products
                                .map((product) => product.replaceAll("_", " "))
                                .join(" · ")
                            : "Products unavailable"}
                        </span>
                      </li>
                    ))}
                </ul>
              )}
            </Panel>
            <Panel title="Analysis currency" description="Metadata from existing precomputed outputs.">
              <dl className="space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-sm text-slate-500">Latest analysis generated</dt>
                  <dd className="text-right text-sm font-semibold text-slate-800">
                    {formatDate(summary.latest_analysis_generated_at)}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-sm text-slate-500">Most recent satellite date</dt>
                  <dd className="text-right text-sm font-semibold text-slate-800">
                    {formatDate(summary.latest_satellite_acquisition)}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-sm text-slate-500">Reference agreement</dt>
                  <dd className="text-right text-sm font-semibold text-slate-800">
                    {formatPercent(summary.land_cover_reference_agreement * 100)}
                  </dd>
                </div>
              </dl>
              <div className="mt-5 flex flex-wrap gap-2">
                <Link
                  className="rounded-lg bg-emerald-800 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-900"
                  href="/heat-map"
                >
                  Explore heat map
                </Link>
                <Link
                  className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  href="/susceptibility"
                >
                  View susceptibility
                </Link>
              </div>
            </Panel>
          </div>

          <div className="mt-5">
            <Caveat>
              The temperature series represents land surface temperature observed on four acquisition dates, not air temperature. Four scenes do not establish a long-term trend, and hotspot categories are scene-relative rather than an absolute urban-versus-rural heat-island measurement.
            </Caveat>
          </div>
        </>
      ) : (
        <Panel>
          <p className="text-sm text-slate-600">Summary statistics are unavailable.</p>
        </Panel>
      )}
    </div>
  );
}
