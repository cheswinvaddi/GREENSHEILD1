import { Panel } from "@/components/ui/panel";

export type MapLayer =
  | "lst"
  | "intensity"
  | "hotspots"
  | "land_cover"
  | "susceptibility"
  | "recommendations"
  | "wards"
  | "none";

export type ManagedMapLayer = Exclude<MapLayer, "none">;

export const managedLayers: Array<{
  id: ManagedMapLayer;
  label: string;
  description: string;
}> = [
  {
    id: "lst",
    label: "Land surface temperature",
    description: "Existing Landsat LST in Celsius; display stretch is visible-window relative.",
  },
  {
    id: "intensity",
    label: "Heat intensity",
    description: "Five existing scene-relative temperature anomaly categories.",
  },
  {
    id: "hotspots",
    label: "Heat hotspots",
    description: "Scene-relative hotspot pixels from the selected Landsat observation.",
  },
  {
    id: "land_cover",
    label: "Land-cover classification",
    description: "Exploratory five-class map; class uncertainty is not removed.",
  },
  {
    id: "susceptibility",
    label: "Heat susceptibility",
    description: "Weighted-overlay screening surface, not a human health-risk prediction.",
  },
  {
    id: "recommendations",
    label: "Cooling recommendations",
    description: "Evidence-screened suggestions, not confirmed available land parcels.",
  },
  {
    id: "wards",
    label: "GHMC ward boundaries",
    description: "Existing GHMC ward polygons in geographic coordinates.",
  },
];

interface LegendEntry {
  label: string;
  color: string;
}

const legends: Partial<Record<MapLayer, LegendEntry[]>> = {
  intensity: [
    { label: "Below scene mean", color: "#3d82b7" },
    { label: "Near scene mean", color: "#a9c5d8" },
    { label: "Hotspot", color: "#f4d35e" },
    { label: "High hotspot", color: "#ee964b" },
    { label: "Extreme hotspot", color: "#c44536" },
  ],
  hotspots: [{ label: "Scene-relative hotspot", color: "#d73027" }],
  land_cover: [
    { label: "Built-up", color: "#d95757" },
    { label: "Vegetation", color: "#308767" },
    { label: "Water", color: "#38a7d6" },
    { label: "Bare land", color: "#d8a34c" },
    { label: "Agricultural land", color: "#78a849" },
  ],
  susceptibility: [
    { label: "Very Low", color: "#17856d" },
    { label: "Low", color: "#72b56a" },
    { label: "Moderate", color: "#f2d35e" },
    { label: "High", color: "#ee964b" },
    { label: "Very High", color: "#c44536" },
  ],
  recommendations: [
    { label: "Tree plantation", color: "#247a50" },
    { label: "Urban parks", color: "#54a96a" },
    { label: "Green roofs", color: "#74b488" },
    { label: "Cool roofs", color: "#499bb5" },
    { label: "Green corridors", color: "#6d9c3d" },
    { label: "Waterbody conservation", color: "#3389b5" },
    { label: "Permeable surfaces", color: "#c28b45" },
  ],
  wards: [{ label: "GHMC ward boundary", color: "#126b50" }],
};

const recommendationLabels: Record<string, string> = {
  tree_plantation: "Tree plantation",
  urban_parks: "Urban parks",
  green_roofs: "Green roofs",
  cool_roofs: "Cool roofs",
  green_corridor: "Green corridors",
  green_corridors: "Green corridors",
  waterbody_conservation: "Waterbody conservation",
  permeable_surfaces: "Permeable surfaces",
};

const recommendationColors: Record<string, string> = {
  tree_plantation: "#247a50",
  urban_parks: "#54a96a",
  green_roofs: "#74b488",
  cool_roofs: "#499bb5",
  green_corridor: "#6d9c3d",
  green_corridors: "#6d9c3d",
  waterbody_conservation: "#3389b5",
  permeable_surfaces: "#c28b45",
};

export function recommendationColor(type: unknown): string {
  return typeof type === "string" ? recommendationColors[type] ?? "#64748b" : "#64748b";
}

export function recommendationLabel(type: unknown): string {
  return typeof type === "string" ? recommendationLabels[type] ?? type : "Intervention";
}

export function MapLegend({ layer }: { layer: MapLayer }) {
  const entries = legends[layer];
  if (layer === "none") return null;

  return (
    <Panel
      className="p-4 sm:p-4"
      title="Map legend"
      description={
        layer === "lst"
          ? "Land surface temperature; colour stretch is recalculated for each visible window."
          : layer === "hotspots"
            ? "Only positive hotspot pixels are drawn; masked pixels are transparent."
            : layer === "wards"
              ? "GHMC ward outlines; ward coverage may be incomplete in source data."
            : "NoData and pixels outside the study area remain transparent."
      }
    >
      {layer === "lst" ? (
        <div>
          <div
            aria-label="Cool to warm temperature colour scale"
            className="h-3 rounded-full"
            style={{
              background:
                "linear-gradient(90deg, #2c7bb6 0%, #abd9e9 25%, #ffffbf 50%, #fdae61 75%, #d7191c 100%)",
            }}
          />
          <div className="mt-2 flex justify-between text-xs text-slate-500">
            <span>Cooler in window</span>
            <span>Warmer in window</span>
          </div>
        </div>
      ) : (
        <ul className="flex flex-wrap gap-x-5 gap-y-3">
          {(entries ?? []).map((entry) => (
            <li className="flex items-center gap-2 text-xs text-slate-700" key={entry.label}>
              <span
                aria-hidden
                className="h-3 w-3 rounded-sm ring-1 ring-black/10"
                style={{ backgroundColor: entry.color }}
              />
              {entry.label}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
