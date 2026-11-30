import { fireEvent, render, screen } from "@testing-library/react";
import {
  LayerManager,
  type MapLayerOpacity,
  type MapLayerVisibility,
} from "@/components/maps/layer-manager";

const visibility: MapLayerVisibility = {
  lst: true,
  intensity: false,
  hotspots: false,
  land_cover: false,
  susceptibility: false,
  recommendations: false,
  wards: true,
};

const opacity: MapLayerOpacity = {
  lst: 0.78,
  intensity: 0.86,
  hotspots: 0.86,
  land_cover: 0.86,
  susceptibility: 0.86,
  recommendations: 0.75,
  wards: 1,
};

describe("map layer manager", () => {
  it("toggles independent layers and reports opacity changes", () => {
    const onVisibilityChange = jest.fn();
    const onOpacityChange = jest.fn();
    render(
      <LayerManager
        onOpacityChange={onOpacityChange}
        onVisibilityChange={onVisibilityChange}
        opacity={opacity}
        visibility={visibility}
      />,
    );

    fireEvent.click(screen.getByRole("checkbox", { name: "Show Heat hotspots" }));
    expect(onVisibilityChange).toHaveBeenCalledWith("hotspots", true);

    fireEvent.change(
      screen.getByRole("slider", { name: "Land surface temperature opacity" }),
      { target: { value: "35" } },
    );
    expect(onOpacityChange).toHaveBeenCalledWith("lst", 0.35);

    fireEvent.change(
      screen.getByRole("slider", { name: "GHMC ward boundaries opacity" }),
      { target: { value: "50" } },
    );
    expect(onOpacityChange).toHaveBeenCalledWith("wards", 0.5);
  });
});
