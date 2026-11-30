"use client";

import { useCallback } from "react";
import { DistributionChart } from "@/components/charts/distribution-chart";
import { Caveat } from "@/components/ui/caveat";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { GeoMap } from "@/components/maps/map-client";
import { MapLegend } from "@/components/maps/map-legend";
import { api } from "@/lib/api";
import { formatNumber, formatPercent } from "@/lib/format";
import { useRemote } from "@/hooks/use-remote";

const colors: Record<string, string> = {
  "Built-up": "#d95757",
  Vegetation: "#308767",
  Water: "#38a7d6",
  "Bare land": "#d8a34c",
  "Agricultural land": "#78a849",
};

const descriptions: Record<string, string> = {
  "Built-up": "Predicted impervious or developed surface class.",
  Vegetation: "Predicted vegetation cover, including tree and other green cover.",
  Water: "Predicted open-water class.",
  "Bare land": "Predicted exposed or sparsely covered ground; precision is weak.",
  "Agricultural land": "Predicted agricultural cover; precision is weak.",
};

export default function LandCoverPage() {
  const loadSummary = useCallback(
    (signal: AbortSignal) => api.dashboardSummary(signal),
    [],
  );
  const { data, error, loading } = useRemote(loadSummary);

  return (
    <div>
      <PageHeader
        title="Land cover"
        description="Explore the existing five-class Sentinel-2 Random Forest classification and its spatially separated evaluation against the 2021 ESA WorldCover reference."
      />
      {loading ? (
        <Panel>
          <LoadingState label="Loading land-cover summary…" />
        </Panel>
      ) : error ? (
        <ErrorState message={error} />
      ) : data ? (
        <>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(320px,0.8fr)]">
            <Panel
              className="p-3 sm:p-4"
              title="Predicted land cover across GHMC"
              description={`${formatPercent(data.land_cover_mapped_percent_of_study_area)} of study area mapped. Pixel classes are model predictions, not field-verified observations.`}
            >
              <GeoMap layer="land_cover" />
            </Panel>
            <div className="space-y-5">
              <MapLegend layer="land_cover" />
              <Panel
                title="Classification reference agreement"
                description="Existing evaluation against ESA WorldCover 2021 reference labels."
              >
                <p className="text-3xl font-semibold tracking-tight text-slate-950">
                  {formatPercent(data.land_cover_reference_agreement * 100)}
                </p>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  Overall accuracy on the documented spatial holdout; it is not an independent contemporary field survey.
                </p>
              </Panel>
            </div>
          </div>

          <div className="mt-5 grid gap-5 xl:grid-cols-2">
            <DistributionChart
              data={data.land_cover_classes.map((item) => ({
                label: item.class_name,
                area_km2: item.area_km2,
                color: colors[item.class_name] ?? "#64748b",
              }))}
              description="Area totals and percentages are reported by the existing analysis summary."
              title="Mapped area by class"
            />
            <Panel
              title="Class-level reference precision"
              description="Precision from the existing holdout evaluation; unavailable metrics remain blank rather than inferred."
            >
              <div className="space-y-3">
                {data.land_cover_classes.map((item) => (
                  <div
                    className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 border-b border-slate-100 pb-3 last:border-0 last:pb-0"
                    key={item.class_name}
                  >
                    <div className="flex items-start gap-3">
                      <span
                        aria-hidden
                        className="mt-1 h-3 w-3 rounded-sm"
                        style={{ backgroundColor: colors[item.class_name] ?? "#64748b" }}
                      />
                      <div>
                        <p className="text-sm font-semibold text-slate-800">{item.class_name}</p>
                        <p className="mt-0.5 text-xs leading-5 text-slate-500">
                          {descriptions[item.class_name] ?? "Existing mapped class."}
                        </p>
                      </div>
                    </div>
                    <div className="text-right">
                      <p className="text-sm font-semibold text-slate-800">
                        {item.reference_precision === null ||
                        item.reference_precision === undefined
                          ? "Unavailable"
                          : formatPercent(item.reference_precision * 100)}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {formatNumber(item.area_km2, 2)} km²
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          </div>

          <div className="mt-5">
            <Caveat title="Exploratory classification with temporal and class-level limitations">
              ESA WorldCover reference labels are from 2021, while the Sentinel-2 imagery is from 2025; land cover may have changed between the reference and observation years. The existing evaluation reports weak precision for bare land and agricultural land. Treat all classes as uncertain predictions, particularly for site-level decisions.
            </Caveat>
          </div>
        </>
      ) : null}
    </div>
  );
}
