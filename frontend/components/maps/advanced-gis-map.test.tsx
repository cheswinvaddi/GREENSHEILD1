import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AdvancedGisMap } from "@/components/maps/advanced-gis-map";
import { api } from "@/lib/api";
import type { MapLayerOpacity, MapLayerVisibility } from "@/components/maps/layer-manager";

const mockMapInstance = {
  fitBounds: jest.fn(),
  getBounds: () => ({
    getEast: () => 78.6,
    getNorth: () => 17.5,
    getSouth: () => 17.2,
    getWest: () => 78.3,
  }),
  invalidateSize: jest.fn(),
  setView: jest.fn(),
};
const mockGeoJsonClick = { current: null as (() => void) | null };
const mockLayer = {
  bindPopup: jest.fn(),
  on: jest.fn((eventName: string, handler: () => void) => {
    if (eventName === "click") mockGeoJsonClick.current = handler;
  }),
};

jest.mock("@/lib/api", () => ({
  api: {
    wardBoundaries: jest.fn(),
    coolingRecommendations: jest.fn(),
    rasterWindow: jest.fn(),
  },
}));

jest.mock("@/components/maps/geo-map", () => ({
  rasterToOverlay: jest.fn(),
}));

jest.mock("leaflet", () => ({
  __esModule: true,
  default: {
    geoJSON: jest.fn(() => ({
      getBounds: () => ({
        isValid: () => true,
        pad: () => ({}),
      }),
    })),
  },
}));

jest.mock("react-leaflet", () => {
  const React = jest.requireActual<typeof import("react")>("react");
  return {
    GeoJSON: ({
      data,
      onEachFeature,
    }: {
      data: { features: Array<{ properties: Record<string, unknown> }> };
      onEachFeature: (feature: { properties: Record<string, unknown> }, layer: typeof mockLayer) => void;
    }) => {
      React.useEffect(() => {
        data.features.forEach((feature) => onEachFeature(feature, mockLayer));
      }, [data, onEachFeature]);
      return (
        <button
          aria-label={`Map feature ${String(
            data.features[0]?.properties.ward_id ??
              data.features[0]?.properties["@id"] ??
              "feature",
          )}`}
          onClick={() => mockGeoJsonClick.current?.()}
          type="button"
        />
      );
    },
    ImageOverlay: () => null,
    MapContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    ScaleControl: () => <div data-testid="map-scale" />,
    TileLayer: () => null,
    useMap: () => mockMapInstance,
    useMapEvents: () => mockMapInstance,
  };
});

const visibility: MapLayerVisibility = {
  lst: false,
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
const wards = {
  type: "FeatureCollection" as const,
  features: [
    {
      type: "Feature" as const,
      geometry: {
        type: "Polygon" as const,
        coordinates: [
          [
            [78.3, 17.2],
            [78.6, 17.2],
            [78.6, 17.5],
            [78.3, 17.2],
          ],
        ],
      },
      properties: { "@id": "WARD-1", name: "Ward Alpha" },
    },
  ],
};
const apiMock = api as jest.Mocked<typeof api>;

describe("advanced GIS map controls", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGeoJsonClick.current = null;
    apiMock.rasterWindow.mockReset();
  });

  it("selects source ward properties and resets the map to the boundary extent", async () => {
    const onWardSelect = jest.fn();
    render(
      <AdvancedGisMap
        date="2025-05-08"
        onWardSelect={onWardSelect}
        opacity={opacity}
        visibility={visibility}
        wards={wards}
      />,
    );

    expect(screen.getByTestId("map-scale")).toBeInTheDocument();
    expect(screen.queryByText("Loading GHMC ward boundaries…")).not.toBeInTheDocument();
    expect(screen.getByTestId("map-coordinates")).toHaveTextContent(
      "Move over map for coordinates",
    );
    fireEvent.click(screen.getByRole("button", { name: "Map feature WARD-1" }));
    expect(onWardSelect).toHaveBeenCalledWith({ "@id": "WARD-1", name: "Ward Alpha" });

    const callsBeforeReset = mockMapInstance.fitBounds.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Reset map extent" }));
    await waitFor(() =>
      expect(mockMapInstance.fitBounds.mock.calls.length).toBeGreaterThan(callsBeforeReset),
    );
  });

  it("provides an explicit full-screen map control", () => {
    render(
      <AdvancedGisMap
        date="2025-05-08"
        opacity={opacity}
        visibility={visibility}
        wards={wards}
      />,
    );
    expect(
      screen.getByRole("button", { name: "Enter full screen map" }),
    ).toBeInTheDocument();
  });

  it("does not keep a supplied missing boundary collection in a loading state", () => {
    render(
      <AdvancedGisMap
        date="2025-05-08"
        opacity={opacity}
        visibility={visibility}
        wards={null}
      />,
    );

    expect(screen.queryByText("Loading GHMC ward boundaries…")).not.toBeInTheDocument();
  });

  it("requests only the visible raster and reports a layer-specific failure", async () => {
    const onLayerStatus = jest.fn();
    apiMock.rasterWindow.mockRejectedValue(new Error("Raster product unavailable."));
    render(
      <AdvancedGisMap
        date="2025-05-08"
        onLayerStatus={onLayerStatus}
        opacity={opacity}
        visibility={{ ...visibility, lst: true }}
        wards={wards}
      />,
    );

    await waitFor(() =>
      expect(apiMock.rasterWindow).toHaveBeenCalledWith(
        "lst",
        "2025-05-08",
        expect.objectContaining({ west: 78.3, east: 78.6 }),
        expect.any(AbortSignal),
      ),
    );
    await waitFor(() =>
      expect(onLayerStatus).toHaveBeenCalledWith(
        "lst",
        { loading: false, error: "Raster product unavailable." },
      ),
    );
  });

  it("invokes the browser full-screen API from the map control", async () => {
    const descriptor = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "requestFullscreen",
    );
    const requestFullscreen = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(HTMLElement.prototype, "requestFullscreen", {
      configurable: true,
      value: requestFullscreen,
    });
    render(
      <AdvancedGisMap
        date="2025-05-08"
        opacity={opacity}
        visibility={visibility}
        wards={wards}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Enter full screen map" }));
    await waitFor(() => expect(requestFullscreen).toHaveBeenCalled());
    if (descriptor) {
      Object.defineProperty(HTMLElement.prototype, "requestFullscreen", descriptor);
    } else {
      Reflect.deleteProperty(HTMLElement.prototype, "requestFullscreen");
    }
  });
});
