"use client";

import { useCallback, useMemo, useState } from "react";
import { DistributionChart } from "@/components/charts/distribution-chart";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { useRemote } from "@/hooks/use-remote";
import { api, isOptionalDatabaseUnavailable } from "@/lib/api";
import { formatArea, formatNumber, formatPercent, titleCase } from "@/lib/format";
import type { DatabasePage, DatabaseScenario, Scenario, ScenarioCatalog } from "@/types/api";

const interventions = [
  ["", "All intervention types"],
  ["vegetation_increase", "Increase vegetation coverage"],
  ["builtup_to_green_space", "Convert built-up to green space"],
  ["green_roofs", "Green roofs"],
  ["tree_coverage", "Increase tree coverage"],
  ["green_corridors", "Create green corridors"],
] as const;
const percentages = ["", "5", "10", "20"];
const emptyScenarios: Scenario[] = [];
const chartInterventionLabels: Record<string, string> = {
  vegetation_increase: "Vegetation",
  builtup_to_green_space: "Built-up→green",
  green_roofs: "Green roofs",
  tree_coverage: "Trees",
  green_corridors: "Corridors",
};

interface ScenarioBundle {
  catalog: ScenarioCatalog;
  database: DatabasePage<DatabaseScenario> | null;
}

export default function SimulationPage() {
  const [interventionType, setInterventionType] = useState("");
  const [percentage, setPercentage] = useState("");
  const loadScenarios = useCallback(async (signal: AbortSignal): Promise<ScenarioBundle> => {
    const [catalog, database] = await Promise.all([
      api.scenarioCatalog(
        interventionType || undefined,
        percentage ? Number(percentage) : undefined,
        signal,
      ),
      api
        .databaseScenarios(interventionType || undefined, signal)
        .catch((error: unknown) => {
          if (isOptionalDatabaseUnavailable(error)) return null;
          throw error;
        }),
    ]);
    const filteredCatalog =
      percentage && !interventionType
        ? {
            ...catalog,
            scenarios: catalog.scenarios.filter(
              (scenario) => scenario.requested_percent_of_eligible === Number(percentage),
            ),
          }
        : catalog;
    return { catalog: filteredCatalog, database };
  }, [interventionType, percentage]);
  const { data, error, loading } = useRemote(loadScenarios);
  const scenarios = data?.catalog.scenarios ?? emptyScenarios;
  const selected = scenarios[0];
  const scenarioChart = useMemo(
    () =>
      scenarios.map((scenario) => ({
        label: `${chartInterventionLabels[scenario.intervention_type] ?? titleCase(scenario.intervention_type)} ${formatNumber(
          scenario.requested_percent_of_eligible,
          0,
        )}%`,
        area_km2: scenario.selected_area_km2,
        color: "#32866a",
      })),
    [scenarios],
  );
  const databaseRecordCount = data?.database?.total ?? null;

  return (
    <div>
      <PageHeader
        title="Intervention scenario simulation"
        description="Compare existing percentage-based Phase 9 scenario outputs. The interface reads precomputed products and does not run or calibrate a cooling model."
        action={
          <div className="flex flex-wrap gap-2">
            <label className="sr-only" htmlFor="scenario-type">
              Filter by intervention type
            </label>
            <select
              className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700 shadow-sm outline-none focus:border-emerald-500"
              id="scenario-type"
              onChange={(event) => setInterventionType(event.target.value)}
              value={interventionType}
            >
              {interventions.map(([value, label]) => (
                <option key={value || "all"} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <label className="sr-only" htmlFor="scenario-percent">
              Filter by requested percentage of eligible area
            </label>
            <select
              className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700 shadow-sm outline-none focus:border-emerald-500"
              id="scenario-percent"
              onChange={(event) => setPercentage(event.target.value)}
              value={percentage}
            >
              <option value="">All percentages</option>
              {percentages.slice(1).map((value) => (
                <option key={value} value={value}>
                  {value}% of eligible area
                </option>
              ))}
            </select>
          </div>
        }
      />

      {loading ? (
        <Panel>
          <LoadingState label="Loading existing scenario catalog and optional database records…" />
        </Panel>
      ) : error ? (
        <ErrorState message={error} />
      ) : !data || scenarios.length === 0 ? (
        <Panel>
          <p className="text-sm text-slate-600">
            No stored scenarios match the selected filters.
          </p>
        </Panel>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-900">
              {scenarios.length} precomputed scenarios
            </span>
            {databaseRecordCount === null ? (
              <span className="text-xs text-slate-500">
                PostGIS is not configured; showing the file-backed scenario catalog.
              </span>
            ) : (
              <span className="text-xs text-slate-500">
                Database scenario records available: {databaseRecordCount}
              </span>
            )}
          </div>

          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(320px,0.8fr)]">
            <Panel
              title={selected ? `${selected.scenario_id} · scenario map` : "Scenario map"}
              description="Existing before/after comparison map from the Phase 9 product catalog."
            >
              {selected ? (
                <div
                  aria-label={`Before and after scenario map for ${selected.scenario_id}`}
                  className="aspect-[1.45] w-full rounded-xl border border-slate-200 bg-slate-50 bg-contain bg-center bg-no-repeat"
                  role="img"
                  style={{
                    backgroundImage: `url("${api.assetUrl(selected.map_url)}")`,
                  }}
                />
              ) : null}
            </Panel>
            <div className="space-y-5">
              <Panel
                title="Selected scenario"
                description={selected?.intervention ?? "Intervention detail is unavailable."}
              >
                {selected ? (
                  <dl className="space-y-3">
                    <ScenarioMetric
                      label="Requested allocation"
                      value={`${formatNumber(selected.requested_percent_of_eligible, 0)}% of eligible area`}
                    />
                    <ScenarioMetric
                      label="Eligible area"
                      value={formatArea(selected.eligible_area_km2)}
                    />
                    <ScenarioMetric
                      label="Selected area"
                      value={formatArea(selected.selected_area_km2)}
                    />
                    <ScenarioMetric
                      label="Actual eligible-area coverage"
                      value={formatPercent(selected.actual_coverage_percent_of_eligible)}
                    />
                    <ScenarioMetric
                      label="Vegetation class area change"
                      value={formatArea(selected.vegetation_area_change_km2)}
                    />
                    <p className="border-t border-slate-100 pt-3 text-xs leading-5 text-slate-600">
                      {selected.qualitative_cooling_potential}
                    </p>
                  </dl>
                ) : null}
              </Panel>
              <DistributionChart
                data={scenarioChart}
                description="Selected allocation area from each returned scenario. Values do not represent cooling."
                rotateLabels
                title="Scenario selected-area comparison"
              />
            </div>
          </div>

          <div className="mt-5">
            <Panel
              title="Scenario comparison"
              description="Existing API-reported coverage and land-cover allocation outputs."
            >
              <div className="max-h-[440px] overflow-auto">
                <table className="w-full min-w-[720px] border-collapse text-left text-sm">
                  <thead className="sticky top-0 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="px-3 py-3">Scenario</th>
                      <th className="px-3 py-3 text-right">Eligible area</th>
                      <th className="px-3 py-3 text-right">Selected area</th>
                      <th className="px-3 py-3 text-right">Coverage</th>
                      <th className="px-3 py-3 text-right">Vegetation area change</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {scenarios.map((scenario) => (
                      <tr className="hover:bg-slate-50/80" key={scenario.scenario_id}>
                        <td className="px-3 py-3">
                          <p className="font-medium text-slate-800">{scenario.scenario_id}</p>
                          <p className="text-xs text-slate-500">
                            {scenario.intervention} · {scenario.requested_percent_of_eligible}%
                          </p>
                        </td>
                        <td className="px-3 py-3 text-right text-slate-700">
                          {formatArea(scenario.eligible_area_km2)}
                        </td>
                        <td className="px-3 py-3 text-right text-slate-700">
                          {formatArea(scenario.selected_area_km2)}
                        </td>
                        <td className="px-3 py-3 text-right text-slate-700">
                          {formatPercent(scenario.actual_coverage_percent_of_eligible)}
                        </td>
                        <td className="px-3 py-3 text-right text-slate-700">
                          {formatArea(scenario.vegetation_area_change_km2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          </div>

          <div className="mt-5">
            <Caveat title="Hypothetical allocation, not predicted temperature change">
              These maps and summaries show hypothetical intervention allocation over existing screening masks. They are not observed future land cover or actual temperature changes. No calibrated physical or empirical cooling model is available; temperature reductions are therefore not calculated or displayed. Selected pixels do not establish land availability, ownership, or feasibility.
            </Caveat>
          </div>
        </>
      )}
    </div>
  );
}

function ScenarioMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <dt className="text-xs leading-5 text-slate-500">{label}</dt>
      <dd className="text-right text-sm font-semibold text-slate-800">{value}</dd>
    </div>
  );
}
