import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import HeatMapPage from "@/app/heat-map/page";
import { api } from "@/lib/api";

jest.mock("@/lib/api", () => ({
  api: {
    acquisitions: jest.fn(),
    wardBoundaries: jest.fn(),
    wardStatistics: jest.fn(),
    wardRecommendationStatistics: jest.fn(),
    hotspotInfo: jest.fn(),
    databaseSusceptibility: jest.fn(),
    databaseHeatStatistics: jest.fn(),
    coolingRecommendations: jest.fn(),
    rasterWindow: jest.fn(),
  },
  isOptionalDatabaseUnavailable: (error: { status?: number }) =>
    error.status === 503,
}));

jest.mock("@/components/maps/map-client", () => ({
  AdvancedGisMap: ({
    date,
    comparisonDate,
    onBoundsChange,
    onWardSelect,
  }: {
    date: string;
    comparisonDate?: string;
    onBoundsChange?: (bounds: {
      west: number;
      south: number;
      east: number;
      north: number;
    }) => void;
    onWardSelect?: (properties: Record<string, unknown> | null) => void;
  }) => {
    const React = jest.requireActual<typeof import("react")>("react");
    React.useEffect(() => {
      onBoundsChange?.({
        west: 78.3,
        south: 17.2,
        east: 78.6,
        north: 17.5,
      });
    }, [onBoundsChange]);
    return (
      <div>
        <span data-testid="map-date">{date}</span>
        <span data-testid="comparison-date">{comparisonDate ?? ""}</span>
        <button
          onClick={() =>
            onWardSelect?.({ "@id": "WARD-1", name: "Ward Alpha" })
          }
          type="button"
        >
          Simulate ward selection
        </button>
      </div>
    );
  },
}));

const apiMock = api as jest.Mocked<typeof api>;

const acquisitionDates = [
  "2025-04-14",
  "2025-04-22",
  "2025-04-30",
  "2025-05-08",
];

const wardCollection = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [78.3, 17.2],
            [78.6, 17.2],
            [78.6, 17.5],
            [78.3, 17.2],
          ],
        ],
      },
      properties: { "@id": "WARD-1", name: "Ward Alpha", area_km2: 2.5 },
    },
    {
      type: "Feature",
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [78.6, 17.2],
            [78.9, 17.2],
            [78.9, 17.5],
            [78.6, 17.2],
          ],
        ],
      },
      properties: { ward_id: "WARD-2", ward_name: "Ward Beta", area_km2: 3.5 },
    },
  ],
};

function scene(date: string, mean: number) {
  return {
    acquisition_date: date,
    valid_pixels: 100,
    valid_percent_of_ghmc_pixel_centers: 90,
    mean_lst_c: mean,
    median_lst_c: mean - 1,
    hotspot_threshold_z: 1,
    hotspot_threshold_c: mean + 2,
    hotspot_pixels: 10,
    hotspot_area_km2: 9,
    hotspot_percent_of_valid_pixels: 10,
    interpretation: "Scene-relative LST.",
  };
}

const wardStats = {
  ward_id: "WARD-1",
  ward_name: "Ward Alpha",
  ward_boundary_area_km2: 2.5,
  rasterized_ward_area_km2: 2.4,
  assessed_area_km2: 2.3,
  valid_pixel_count: 100,
  data_coverage_percent_of_rasterized_ward: 95,
  coverage_percent_of_ward_polygon_area: 92,
  mean_susceptibility_score: 0.62,
  median_susceptibility_score: 0.6,
  class_areas_km2: { High: 0.4, "Very High": 0.2 },
  class_percentages: { High: 17, "Very High": 9 },
};

function stubDownloadBrowser() {
  const originalCreateObjectURL = URL.createObjectURL;
  const createObjectURL = jest.fn().mockReturnValue("blob:test-export");
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: createObjectURL,
  });
  const anchorClick = jest
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});
  const restore = () => {
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: originalCreateObjectURL,
    });
    anchorClick.mockRestore();
  };
  return { createObjectURL, restore };
}

describe("advanced heat map page", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    apiMock.acquisitions.mockResolvedValue(
      acquisitionDates.map((date) => ({
        acquisition_date: date,
        satellite: "Landsat 8",
        scene_id: `scene-${date}`,
        available_products: ["land_surface_temperature", "hotspot_raster"],
      })),
    );
    apiMock.wardBoundaries.mockResolvedValue(wardCollection as never);
    apiMock.wardStatistics.mockResolvedValue({
      crs: "EPSG:32644",
      resolution_m: 30,
      total_wards: 2,
      returned_wards: 2,
      wards: [
        wardStats,
        {
          ...wardStats,
          ward_id: "WARD-2",
          ward_name: "Ward Beta",
          mean_susceptibility_score: 0.44,
        },
      ],
    });
    apiMock.wardRecommendationStatistics.mockResolvedValue({
      total_wards: 2,
      returned_wards: 2,
      wards: [
        {
          ward_id: "WARD-1",
          ward_name: "Ward Alpha",
          ward_boundary_area_km2: 2.5,
          assessed_area_km2: 2.3,
          high_or_very_high_area_km2: 0.6,
          persistent_heat_focus_area_km2: 0.3,
          built_up_area_km2: 1.2,
          vegetation_area_km2: 0.4,
          low_vegetation_area_km2: 0.5,
          built_up_low_vegetation_focus_area_km2: 0.4,
          high_ndbi_low_moisture_focus_area_km2: 0.2,
          waterbody_near_focus_area_km2: 0.1,
          tree_plantation_screened_area_km2: 0.2,
          green_corridor_screened_area_km2: 0.1,
          permeable_surface_screened_area_km2: 0.1,
          recommended_interventions: ["tree_plantation"],
          priority_level: "High",
          estimated_intervention_area_km2: 0.4,
          area_qualification: "Screened area, not confirmed availability.",
        },
        {
          ward_id: "WARD-2",
          ward_name: "Ward Beta",
          priority_level: "Moderate",
          estimated_intervention_area_km2: null,
          recommended_interventions: [],
        },
      ],
    } as never);
    apiMock.hotspotInfo.mockImplementation(async (date) => scene(date, date.endsWith("14") ? 40 : 42));
    apiMock.databaseSusceptibility.mockRejectedValue({ status: 503 });
    apiMock.databaseHeatStatistics.mockRejectedValue({ status: 503 });
  });

  it("uses actual scene dates and changes the selected heat observation", async () => {
    render(<HeatMapPage />);
    const selector = await screen.findByRole("combobox", {
      name: "Selected Landsat acquisition date",
    });
    fireEvent.change(selector, { target: { value: "2025-04-14" } });

    expect(screen.getByTestId("map-date")).toHaveTextContent("2025-04-14");
    await waitFor(() =>
      expect(screen.getByText("40°C")).toBeInTheDocument(),
    );
  });

  it("compares only selected scene statistics and exposes the second date overlay", async () => {
    render(<HeatMapPage />);
    const comparisonSelector = await screen.findByRole("combobox", {
      name: "Comparison Landsat acquisition date",
    });
    fireEvent.change(comparisonSelector, { target: { value: "2025-04-14" } });
    fireEvent.click(screen.getByLabelText("Overlay comparison LST on the map"));

    expect(screen.getByTestId("comparison-date")).toHaveTextContent("2025-04-14");
    expect(await screen.findByText("Selected minus comparison scene")).toBeInTheDocument();
    expect(screen.getByText("+2 °C")).toBeInTheDocument();
  });

  it("searches source ward names, displays unavailable database fields, and compares ward summaries", async () => {
    render(<HeatMapPage />);
    const search = await screen.findByLabelText("Search GHMC ward by name or identifier");
    fireEvent.change(search, { target: { value: "Ward Alpha" } });
    fireEvent.click(await screen.findByRole("button", { name: /Ward Alpha WARD-1/ }));

    expect(await screen.findByText("Ward ID: WARD-1")).toBeInTheDocument();
    expect(await screen.findAllByText("Unavailable")).not.toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Compare selected ward with another ward"), {
      target: { value: "WARD-2" },
    });
    expect(await screen.findByText("Ward Beta")).toBeInTheDocument();
    expect(screen.getByText("0.44")).toBeInTheDocument();
  });

  it("exports the actual ward boundaries as GeoJSON", async () => {
    const { restore: restoreDownloads } = stubDownloadBrowser();
    render(<HeatMapPage />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Download GHMC ward boundaries" }),
    );

    await waitFor(() => expect(apiMock.wardBoundaries).toHaveBeenCalled());
    restoreDownloads();
  });

  it("exports selected ward CSV and the bounded raster window using actual API products", async () => {
    const { createObjectURL, restore: restoreDownloads } = stubDownloadBrowser();
    apiMock.rasterWindow.mockResolvedValue({
      data: new ArrayBuffer(16),
      width: 2,
      height: 2,
      crs: "EPSG:32644",
    });
    render(<HeatMapPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Simulate ward selection" }));
    await screen.findByText("Ward ID: WARD-1");
    await waitFor(() =>
      expect(apiMock.databaseHeatStatistics).toHaveBeenCalledWith(
        "WARD-1",
        undefined,
        expect.any(AbortSignal),
      ),
    );
    await waitFor(() =>
      expect(
        screen.queryByText("Loading optional PostGIS ward detail…"),
      ).not.toBeInTheDocument(),
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Export selected ward statistics as CSV" }),
    );
    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Download bounded GeoTIFF" }));

    await waitFor(() =>
      expect(apiMock.rasterWindow).toHaveBeenCalledWith(
        "lst",
        "2025-05-08",
        { west: 78.3, south: 17.2, east: 78.6, north: 17.5 },
      ),
    );
    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(2));
    restoreDownloads();
  });

  it("shows a real acquisition API error instead of fabricating map dates", async () => {
    apiMock.acquisitions.mockRejectedValue(new Error("Acquisition catalog unavailable."));
    render(<HeatMapPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Acquisition catalog unavailable.",
    );
    expect(screen.getByText("Landsat temperature products are not available from the API.")).toBeInTheDocument();
  });
});
