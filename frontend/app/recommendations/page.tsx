"use client";

import { useCallback, useState } from "react";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { GeoMap } from "@/components/maps/map-client";
import {
  MapLegend,
  recommendationColor,
  recommendationLabel,
} from "@/components/maps/map-legend";
import { useRemote } from "@/hooks/use-remote";
import { api } from "@/lib/api";
import { formatArea, titleCase } from "@/lib/format";
import type { GeoFeatureCollection } from "@/types/api";

const interventionTypes = [
  ["", "All interventions"],
  ["tree_plantation", "Tree plantation"],
  ["urban_parks", "Urban parks"],
  ["green_roofs", "Green roofs"],
  ["cool_roofs", "Cool roofs"],
  ["green_corridor", "Green corridors"],
  ["waterbody_conservation", "Waterbody conservation"],
  ["permeable_surfaces", "Permeable surfaces"],
] as const;

function propertyString(
  properties: Record<string, unknown> | null,
  key: string,
): string | null {
  const value = properties?.[key];
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : null;
}

function supportingIndicatorLines(properties: Record<string, unknown> | null): string[] {
  const value = properties?.supporting_indicators;
  if (Array.isArray(value)) {
    return value.filter((item): item is string => typeof item === "string").slice(0, 5);
  }
  if (typeof value !== "object" || value === null) return [];
  return Object.entries(value)
    .slice(0, 5)
    .map(([key, item]) => {
      const label = titleCase(key);
      if (typeof item === "string" || typeof item === "number" || typeof item === "boolean") {
        return `${label}: ${item}`;
      }
      if (Array.isArray(item)) return `${label}: ${item.join(", ")}`;
      return `${label}: recorded`;
    });
}

export default function RecommendationsPage() {
  const [interventionType, setInterventionType] = useState("");
  const loadFeatures = useCallback(
    (signal: AbortSignal) =>
      api.coolingRecommendations(interventionType || undefined, undefined, signal),
    [interventionType],
  );
  const { data, error, loading } = useRemote(loadFeatures);
  const features = data?.features ?? [];
  const visibleFeatures = features.slice(0, 24);

  return (
    <div>
      <PageHeader
        title="Cooling recommendations"
        description="Explore existing rule-based intervention screening features and their supporting indicators."
        action={
          <select
            aria-label="Filter recommendation intervention"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-medium text-slate-700 shadow-sm outline-none focus:border-emerald-500"
            onChange={(event) => setInterventionType(event.target.value)}
            value={interventionType}
          >
            {interventionTypes.map(([value, label]) => (
              <option key={value || "all"} value={value}>
                {label}
              </option>
            ))}
          </select>
        }
      />

      {loading ? (
        <Panel>
          <LoadingState label="Loading recommendations from PostGIS or the existing GeoJSON product…" />
        </Panel>
      ) : error ? (
        <ErrorState message={error} />
      ) : !data || data.features.length === 0 ? (
        <Panel>
          <p className="text-sm text-slate-600">
            No recommendation features are available for this filter.
          </p>
        </Panel>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-900">
              {data.features.length.toLocaleString("en-IN")} spatial features
            </span>
            <span className="text-xs text-slate-500">
              Showing available evidence features; area totals are not parcel availability.
            </span>
          </div>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.7fr)_minmax(300px,0.8fr)]">
            <Panel
              className="p-3 sm:p-4"
              title="Recommendation screening map"
              description="Click a recommendation feature to inspect its ward, priority and stored indicators."
            >
              <GeoMap
                layer="recommendations"
                recommendations={data as GeoFeatureCollection}
              />
            </Panel>
            <div className="space-y-5">
              <MapLegend layer="recommendations" />
              <Panel
                title="Intervention types"
                description="Categories available in the recommendation output."
              >
                <ul className="space-y-2.5">
                  {interventionTypes.slice(1).map(([type, label]) => {
                    const count = features.filter(
                      (feature) =>
                        propertyString(feature.properties, "intervention_type") === type,
                    ).length;
                    return (
                      <li
                        className="flex items-center justify-between gap-3 text-sm"
                        key={type}
                      >
                        <span className="flex items-center gap-2 text-slate-700">
                          <span
                            className="h-2.5 w-2.5 rounded-full"
                            style={{ backgroundColor: recommendationColor(type) }}
                          />
                          {label}
                        </span>
                        <span className="text-xs font-medium text-slate-500">
                          {count > 0 ? count.toLocaleString("en-IN") : "Unavailable"}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </Panel>
            </div>
          </div>

          <div className="mt-5">
            <Panel
              title="Recommendation evidence"
              description={`Displaying ${visibleFeatures.length} of ${features.length} returned features. Supporting values are taken from the API output.`}
            >
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {visibleFeatures.map((feature, index) => {
                  const properties = feature.properties;
                  const ward = propertyString(properties, "ward_id");
                  const type = propertyString(properties, "intervention_type");
                  const priority = propertyString(properties, "priority_level");
                  const areaValue =
                    properties?.screened_area_km2 ??
                    properties?.estimated_intervention_area_km2;
                  const area = typeof areaValue === "number" ? areaValue : null;
                  const indicators = supportingIndicatorLines(properties);
                  return (
                    <article
                      className="rounded-xl border border-slate-200 bg-white p-4"
                      key={String(feature.id ?? `${ward}-${type}-${index}`)}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <p className="text-sm font-semibold text-slate-900">
                            {recommendationLabel(type)}
                          </p>
                          <p className="mt-1 text-xs text-slate-500">
                            {ward ? `Ward ${ward}` : "Ward identifier unavailable"}
                          </p>
                        </div>
                        {priority ? (
                          <span className="shrink-0 rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-bold text-amber-900">
                            {priority}
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-3 text-xs text-slate-600">
                        Screened area: {formatArea(area)}
                      </p>
                      {indicators.length > 0 ? (
                        <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3">
                          {indicators.map((line) => (
                            <li className="text-xs leading-5 text-slate-500" key={line}>
                              {line}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-400">
                          Supporting indicator details unavailable.
                        </p>
                      )}
                    </article>
                  );
                })}
              </div>
            </Panel>
          </div>
          <div className="mt-5">
            <Caveat title="Screened locations are not confirmed available land">
              Recommendation features are evidence-based screening locations, not verified parcels. Land ownership, access, engineering feasibility, utilities and site availability have not been established. Bare-land and agricultural classes are not used as intervention triggers because their Phase 5 precision is weak; other predicted classes also retain classification uncertainty. No temperature reduction is guaranteed.
            </Caveat>
          </div>
        </>
      )}
    </div>
  );
}
