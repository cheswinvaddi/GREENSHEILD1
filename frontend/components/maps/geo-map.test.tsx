import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { GeoMap } from "@/components/maps/geo-map";
import { api } from "@/lib/api";

jest.mock("@/lib/api", () => ({
  api: {
    wardBoundaries: jest.fn(),
  },
}));

jest.mock("geotiff", () => ({
  fromArrayBuffer: jest.fn(),
}));

jest.mock("react-leaflet", () => {
  const mapInstance = {
    getBounds: () => ({
      getEast: () => 78.6,
      getNorth: () => 17.5,
      getSouth: () => 17.2,
      getWest: () => 78.3,
    }),
  };
  return {
    GeoJSON: ({ data }: { data: { features: unknown[] } }) =>
      <div data-feature-count={data.features.length} data-testid="geojson-layer" />,
    ImageOverlay: () => null,
    MapContainer: ({ children }: { children: ReactNode }) =>
      <div data-testid="map-container">{children}</div>,
    TileLayer: () => null,
    useMapEvents: () => mapInstance,
  };
});

describe("interactive map component", () => {
  it("renders returned GHMC ward geometry in the Leaflet layer", async () => {
    jest.mocked(api.wardBoundaries).mockResolvedValue({
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: {
            type: "Polygon",
            coordinates: [
              [
                [78.3, 17.2],
                [78.4, 17.2],
                [78.4, 17.3],
                [78.3, 17.2],
              ],
            ],
          },
          properties: { ward_id: "WARD-1", ward_name: "Ward One" },
        },
      ],
    });

    render(<GeoMap layer="none" />);

    expect(await screen.findByTestId("map-container")).toBeInTheDocument();
    expect(await screen.findByTestId("geojson-layer")).toHaveAttribute(
      "data-feature-count",
      "1",
    );
  });
});
