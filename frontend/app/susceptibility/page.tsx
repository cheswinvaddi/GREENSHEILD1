"use client";

import { useCallback, useMemo, useState } from "react";
import { DistributionChart } from "@/components/charts/distribution-chart";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { GeoMap } from "@/components/maps/map-client";
import { MapLegend } from "@/components/maps/map-legend";
import { useRemote } from "@/hooks/use-remote";
import { api, isOptionalDatabaseUnavailable } from "@/lib/api";
import { formatArea, formatNumber, formatPercent } from "@/lib/format";
import type { DatabaseSusceptibility, WardStatistic } from "@/types/api";

const classColors: Record<string, string> = {
  "Very Low": "#17856d",
  Low: "#72b56a",
  Moderate: "#f2d35e",
  High: "#ee964b",
  "Very High": "#c44536",
};

interface WardRow extends WardStatistic {
  susceptibility_category: string | null;
  susceptibility_score: number | null;
  category_basis: string | null;
}

interface SusceptibilityData {
  wards: WardRow[];
  databaseCategoriesAvailable: boolean;
}

const categories = ["Very Low", "Low", "Moderate", "High", "Very High"];

async function loadSusceptibilityData(signal: AbortSignal): Promise<SusceptibilityData> {
  const statistics = await api.wardStatistics(undefined, signal);
  let databaseItems: DatabaseSusceptibility[] = [];
  try {
    const database = await api.databaseSusceptibility(undefined, undefined, signal);
    databaseItems = database.items;
  } catch (error) {
    if (!isOptionalDatabaseUnavailable(error)) throw error;
  }
  const byWard = new Map(databaseItems.map((item) => [item.ward_id, item]));
  return {
    databaseCategoriesAvailable: databaseItems.length > 0,
    wards: statistics.wards.map((ward) => {
      const database = byWard.get(ward.ward_id);
      return {
        ...ward,
        susceptibility_category: database?.susceptibility_category ?? null,
        susceptibility_score: database?.susceptibility_score ?? null,
        category_basis: database?.category_basis ?? null,
      };
    }),
  };
}

function highAndVeryHighArea(ward: WardRow): number | null {
  const high = ward.class_areas_km2.High;
  const veryHigh = ward.class_areas_km2["Very High"];
  return high === undefined || veryHigh === undefined ? null : high + veryHigh;
}

export default function SusceptibilityPage() {
  const loadSummary = useCallback(
    (signal: AbortSignal) => api.dashboardSummary(signal),
    [],
  );
  const summaryState = useRemote(loadSummary);
  const loadWards = useCallback(
    (signal: AbortSignal) => loadSusceptibilityData(signal),
    [],
  );
  const wardState = useRemote(loadWards);
  const [category, setCategory] = useState("All categories");

  const visibleWards = useMemo(() => {
    const rows = wardState.data?.wards ?? [];
    return rows
      .filter(
        (ward) =>
          category === "All categories" ||
          ward.susceptibility_category === category,
      )
      .sort((a, b) => (highAndVeryHighArea(b) ?? -1) - (highAndVeryHighArea(a) ?? -1));
  }, [category, wardState.data]);
  const wardDetails = useMemo(
    () =>
      Object.fromEntries(
        (wardState.data?.wards ?? []).map((ward) => [
          ward.ward_id,
          ward.susceptibility_category
            ? `${ward.susceptibility_category} (DB category: ${ward.category_basis ?? "basis unavailable"})`
            : `High + Very High assessed area ${formatArea(highAndVeryHighArea(ward))}; category not in the file-backed summary`,
        ]),
      ),
    [wardState.data],
  );

  return (
    <div>
      <PageHeader
        title="Heat susceptibility"
        description="Explore the transparent weighted-overlay susceptibility surface and ward-level summaries based on the existing indicators."
        action={
          wardState.data?.databaseCategoriesAvailable ? (
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <span className="sr-only">Filter wards by susceptibility category</span>
              <select
                aria-label="Filter wards by susceptibility category"
                className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700 shadow-sm outline-none focus:border-emerald-500"
                onChange={(event) => setCategory(event.target.value)}
                value={category}
              >
                <option>All categories</option>
                {categories.map((item) => (
                  <option key={item}>{item}</option>
                ))}
              </select>
            </label>
          ) : wardState.loading ? (
            <span className="status-pill status-neutral">Loading ward categories</span>
          ) : (
            <span className="status-pill status-neutral">
              PostGIS category filter unavailable
            </span>
          )
        }
      />

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.7fr)_minmax(280px,0.7fr)]">
        <Panel
          className="p-3 sm:p-4"
          title="Susceptibility class map"
          description="Raster classes are shown with GHMC ward boundaries. Click a ward for its available summary."
        >
          <GeoMap layer="susceptibility" wardDetails={wardDetails} />
        </Panel>
        <div className="space-y-5">
          <MapLegend layer="susceptibility" />
          {summaryState.loading ? (
            <Panel title="Study-area distribution">
              <LoadingState label="Loading susceptibility areas…" />
            </Panel>
          ) : summaryState.error ? (
            <ErrorState message={summaryState.error} />
          ) : summaryState.data ? (
            <DistributionChart
              data={summaryState.data.susceptibility_classes.map((item) => ({
                label: item.class_name,
                area_km2: item.area_km2,
                color: classColors[item.class_name] ?? "#64748b",
              }))}
              description={`${formatPercent(summaryState.data.susceptibility_valid_percent_of_study_area)} of GHMC polygon area has valid susceptibility values.`}
              title="Area by class"
            />
          ) : null}
        </div>
      </div>

      <div className="mt-5">
        <Panel
          title="Ward-level screening statistics"
          description={
            wardState.data?.databaseCategoriesAvailable
              ? "Area and coverage statistics are file-backed; category and score fields are included where present in PostGIS."
              : "Existing file-backed ward statistics. A single category is not inferred when the database category endpoint is unavailable."
          }
        >
          {wardState.loading ? (
            <LoadingState label="Loading ward statistics and optional database categories…" />
          ) : wardState.error ? (
            <ErrorState message={wardState.error} />
          ) : visibleWards.length === 0 ? (
            <p className="text-sm text-slate-500">No wards match the selected category.</p>
          ) : (
            <div className="max-h-[520px] overflow-auto">
              <table className="w-full min-w-[760px] border-collapse text-left text-sm">
                <thead className="sticky top-0 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-3 py-3">Ward</th>
                    <th className="px-3 py-3">DB category</th>
                    <th className="px-3 py-3 text-right">Mean score</th>
                    <th className="px-3 py-3 text-right">High + Very High</th>
                    <th className="px-3 py-3 text-right">Assessed coverage</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {visibleWards.map((ward) => (
                    <tr className="hover:bg-slate-50/80" key={ward.ward_id}>
                      <td className="px-3 py-3">
                        <p className="font-medium text-slate-800">{ward.ward_name}</p>
                        <p className="text-xs text-slate-500">{ward.ward_id}</p>
                      </td>
                      <td className="px-3 py-3">
                        {ward.susceptibility_category ? (
                          <span className="inline-flex items-center gap-2 text-xs font-medium text-slate-700">
                            <span
                              className="h-2.5 w-2.5 rounded-full"
                              style={{
                                backgroundColor:
                                  classColors[ward.susceptibility_category] ?? "#64748b",
                              }}
                            />
                            {ward.susceptibility_category}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">Unavailable</span>
                        )}
                      </td>
                      <td className="px-3 py-3 text-right text-slate-700">
                        {formatNumber(ward.mean_susceptibility_score, 3)}
                      </td>
                      <td className="px-3 py-3 text-right text-slate-700">
                        {formatArea(highAndVeryHighArea(ward))}
                      </td>
                      <td className="px-3 py-3 text-right text-slate-700">
                        {formatPercent(ward.coverage_percent_of_ward_polygon_area)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <div className="mt-5">
        <Caveat title="Spatial screening, not human heat-risk prediction">
          The weighted overlay is not ground-truth validated and does not predict individual or population health outcomes. The Phase 5 land-cover inputs carry classification uncertainty, including weak bare-land and agricultural precision; this uncertainty propagates into susceptibility. Treat the categories as a relative planning screen, not as measured exposure or a long-term climate trend.
        </Caveat>
      </div>
    </div>
  );
}
