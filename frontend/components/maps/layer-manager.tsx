"use client";

import { managedLayers, MapLegend, type ManagedMapLayer } from "@/components/maps/map-legend";
import { Panel } from "@/components/ui/panel";

export type MapLayerVisibility = Record<ManagedMapLayer, boolean>;
export type MapLayerOpacity = Record<ManagedMapLayer, number>;

interface LayerManagerProps {
  visibility: MapLayerVisibility;
  opacity: MapLayerOpacity;
  onVisibilityChange: (layer: ManagedMapLayer, visible: boolean) => void;
  onOpacityChange: (layer: ManagedMapLayer, opacity: number) => void;
}

export function LayerManager({
  visibility,
  opacity,
  onVisibilityChange,
  onOpacityChange,
}: LayerManagerProps) {
  return (
    <Panel
      title="Map layers"
      description="Toggle products independently. Each raster reads only the visible map extent."
    >
      <ul className="space-y-3">
        {managedLayers.map((layer) => (
          <li
            className="rounded-xl border border-slate-100 bg-slate-50/70 p-3"
            key={layer.id}
          >
            <label className="flex cursor-pointer items-start gap-3">
              <input
                aria-label={`Show ${layer.label}`}
                checked={visibility[layer.id]}
                className="mt-1 h-4 w-4 accent-emerald-800"
                onChange={(event) =>
                  onVisibilityChange(layer.id, event.currentTarget.checked)
                }
                type="checkbox"
              />
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-slate-800">
                  {layer.label}
                </span>
                <span className="mt-0.5 block text-xs leading-5 text-slate-500">
                  {layer.description}
                </span>
              </span>
            </label>
            {visibility[layer.id] ? (
              <div className="ml-7 mt-3">
                <label className="flex items-center gap-3 text-xs text-slate-600">
                  <span className="shrink-0">Opacity</span>
                  <input
                    aria-label={`${layer.label} opacity`}
                    className="min-w-0 flex-1 accent-emerald-800"
                    max={100}
                    min={0}
                    onChange={(event) =>
                      onOpacityChange(layer.id, Number(event.currentTarget.value) / 100)
                    }
                    step={5}
                    type="range"
                    value={Math.round(opacity[layer.id] * 100)}
                  />
                  <span className="w-9 text-right tabular-nums">
                    {Math.round(opacity[layer.id] * 100)}%
                  </span>
                </label>
                <div className="mt-3">
                  <MapLegend layer={layer.id} />
                </div>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function updateLayerVisibility(
  visibility: MapLayerVisibility,
  layer: ManagedMapLayer,
  visible: boolean,
): MapLayerVisibility {
  return { ...visibility, [layer]: visible };
}
