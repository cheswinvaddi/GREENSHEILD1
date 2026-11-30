import { ApiError, api } from "@/lib/api";

function response(
  body: unknown,
  status = 200,
  headers = new Headers({ "content-type": "application/json" }),
): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers,
    json: async () => body,
    arrayBuffer: async () => new ArrayBuffer(16),
  } as Response;
}

describe("API client", () => {
  const fetchMock: jest.MockedFunction<typeof fetch> = jest.fn();

  beforeEach(() => {
    global.fetch = fetchMock;
  });

  afterEach(() => {
    fetchMock.mockReset();
  });

  it("requests and returns the typed dashboard summary", async () => {
    const summary = {
      study_area: "GHMC",
      total_wards: 145,
      cooling_recommendation_count: 696,
    };
    fetchMock.mockResolvedValue(response(summary));

    await expect(api.dashboardSummary()).resolves.toMatchObject(summary);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/api/v1/dashboard/summary");
  });

  it("surfaces API error detail and status", async () => {
    fetchMock.mockResolvedValue(response({ detail: "Database unavailable." }, 503));

    await expect(api.databaseScenarios()).rejects.toMatchObject({
      message: "Database unavailable.",
      status: 503,
    } satisfies Partial<ApiError>);
  });

  it("falls back to the file-backed ward boundaries only for an unavailable database", async () => {
    fetchMock
      .mockResolvedValueOnce(response({ detail: "Database is not configured." }, 503))
      .mockResolvedValueOnce(
        response({
          type: "FeatureCollection",
          features: [],
        }),
      );

    await expect(api.wardBoundaries()).resolves.toEqual({
      type: "FeatureCollection",
      features: [],
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(String(fetchMock.mock.calls[1][0])).toContain("/api/v1/wards/boundaries");
  });

  it("requests a bounded raster window and reads response metadata", async () => {
    fetchMock.mockResolvedValue(
      response(
        null,
        200,
        new Headers({
          "X-Raster-CRS": "EPSG:32644",
          "X-Raster-Width": "12",
          "X-Raster-Height": "8",
        }),
      ),
    );

    const result = await api.heatRaster("2025-05-08", "lst", {
      west: 78.3,
      south: 17.2,
      east: 78.6,
      north: 17.5,
    });

    expect(result).toMatchObject({
      width: 12,
      height: 8,
      crs: "EPSG:32644",
    });
    const requestedUrl = new URL(String(fetchMock.mock.calls[0][0]));
    expect(requestedUrl.pathname).toContain("/heat-maps/2025-05-08");
    expect(requestedUrl.searchParams.get("layer")).toBe("lst");
    expect(requestedUrl.searchParams.get("west")).toBe("78.3");
  });

  it("resolves backend asset paths without duplicating an API prefix", () => {
    expect(api.assetUrl("/api/v1/intervention-scenarios/example/map")).toBe(
      "http://127.0.0.1:8000/api/v1/intervention-scenarios/example/map",
    );
  });

  it("cancels stale raster fetches and caches completed bounded windows", async () => {
    fetchMock.mockResolvedValue(
      response(
        null,
        200,
        new Headers({
          "X-Raster-CRS": "EPSG:32644",
          "X-Raster-Width": "2",
          "X-Raster-Height": "2",
        }),
      ),
    );
    const controller = new AbortController();
    const bounds = { west: 78.321, south: 17.221, east: 78.421, north: 17.321 };

    const first = await api.heatRaster("2025-01-01", "lst", bounds, controller.signal);
    const second = await api.heatRaster("2025-01-01", "lst", bounds);

    expect(first.data).not.toBe(second.data);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });

  it("preserves AbortError instead of converting request cancellation to an API failure", async () => {
    const aborted = new DOMException("Aborted", "AbortError");
    fetchMock.mockRejectedValue(aborted);

    await expect(
      api.heatRaster(
        "2025-01-02",
        "lst",
        { west: 78.32, south: 17.22, east: 78.42, north: 17.32 },
        new AbortController().signal,
      ),
    ).rejects.toBe(aborted);
  });
});
