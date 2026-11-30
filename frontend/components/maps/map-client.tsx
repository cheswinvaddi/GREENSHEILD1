"use client";

import dynamic from "next/dynamic";
import type { AdvancedGisMapProps } from "@/components/maps/advanced-gis-map";
import type { GeoMapProps } from "@/components/maps/geo-map";

const ClientGeoMap = dynamic(
  () => import("@/components/maps/geo-map").then((module) => module.GeoMap),
  {
    ssr: false,
    loading: () => (
      <div
        className="grid min-h-[420px] place-items-center rounded-xl border border-slate-200 bg-slate-50 text-sm text-slate-500"
        role="status"
      >
        Loading interactive map…
      </div>
    ),
  },
);

export function GeoMap(props: GeoMapProps) {
  return <ClientGeoMap {...props} />;
}

const ClientAdvancedGisMap = dynamic(
  () =>
    import("@/components/maps/advanced-gis-map").then(
      (module) => module.AdvancedGisMap,
    ),
  {
    ssr: false,
    loading: () => (
      <div
        className="grid min-h-[420px] place-items-center rounded-xl border border-slate-200 bg-slate-50 text-sm text-slate-500"
        role="status"
      >
        Loading interactive GIS map…
      </div>
    ),
  },
);

export function AdvancedGisMap(props: AdvancedGisMapProps) {
  return <ClientAdvancedGisMap {...props} />;
}
