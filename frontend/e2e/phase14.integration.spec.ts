import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";

const projectRoot = path.resolve(__dirname, "../..");
const localProductsAvailable = existsSync(
  path.join(projectRoot, "data/processed/landsat/lst"),
);
const apiBaseUrl = "http://127.0.0.1:38100/api/v1";

test.skip(
  !localProductsAvailable,
  "Ignored scientific products are not present; browser integration requires the local data inventory.",
);

test.beforeEach(async ({ page }) => {
  await page.route("**/tile.openstreetmap.org/**", (route) => route.abort());
});

async function saveScreenshot(
  page: Page,
  testInfo: TestInfo,
  filename: string,
): Promise<void> {
  await page.screenshot({
    path: testInfo.outputPath(filename),
    fullPage: true,
  });
}

async function readDownload(download: {
  path: () => Promise<string | null>;
}): Promise<Buffer> {
  const filePath = await download.path();
  if (!filePath) throw new Error("The browser did not save the requested download.");
  return readFile(filePath);
}

function wardValue(
  properties: Record<string, unknown>,
  keys: string[],
): string | null {
  for (const key of keys) {
    const value = properties[key];
    if (typeof value === "string" && value.length > 0) return value;
  }
  return null;
}

test("dashboard loads actual metrics, map preview, and four Landsat observations", async ({
  page,
}, testInfo) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Urban heat intelligence" }),
  ).toBeVisible();
  await expect(page.getByText("145", { exact: true })).toBeVisible();
  await expect(
    page.getByLabel("Dashboard map observation date"),
  ).toHaveValue("2025-05-08");
  await expect(
    page.getByLabel("Dashboard map observation date").locator("option"),
  ).toHaveCount(4);
  await expect(page.locator(".leaflet-container").first()).toBeVisible();
  await expect(
    page.getByText(/four acquisition dates, not air temperature/i),
  ).toBeVisible();

  const rasterResponse = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v1/heat-maps/2025-04-14") &&
      response.status() === 200,
  );
  await page
    .getByLabel("Dashboard map observation date")
    .selectOption("2025-04-14");
  expect((await rasterResponse).headers()["x-raster-crs"]).toBe("EPSG:32644");
  await saveScreenshot(page, testInfo, "dashboard.png");
});

test("GIS exploration supports layers, opacity, ward search, comparison, and map controls", async ({
  page,
}, testInfo) => {
  await page.goto("/heat-map");
  await expect(
    page.getByRole("heading", { name: "Interactive heat map" }),
  ).toBeVisible();
  await expect(page.getByLabel("Selected Landsat acquisition date")).toHaveValue(
    "2025-05-08",
  );
  await expect(
    page.getByText(/four observations in a limited period/i),
  ).toBeVisible();

  await page.getByLabel("Show Heat intensity").check();
  await page.getByLabel("Show Heat hotspots").check();
  const opacity = page.getByLabel("Heat intensity opacity");
  await opacity.focus();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowRight");
  await expect(opacity).toHaveValue("5");

  await page
    .getByLabel("Selected Landsat acquisition date")
    .selectOption("2025-04-14");
  await page
    .getByLabel("Comparison Landsat acquisition date")
    .selectOption("2025-04-22");
  const comparisonOverlay = page.getByRole("checkbox", {
    name: "Overlay comparison LST on the map",
  });
  const comparisonRaster = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v1/heat-maps/2025-04-22") &&
      response.status() === 200,
  );
  await comparisonOverlay.check();
  expect((await comparisonRaster).headers()["x-raster-crs"]).toBe("EPSG:32644");
  await expect(page.getByText("Selected minus comparison scene")).toBeVisible();
  await expect(
    page.getByText(/scene differences are not long-term climate trends/i),
  ).toBeVisible();

  const boundaryResponse = await page.request.get(`${apiBaseUrl}/wards/boundaries`);
  expect(boundaryResponse.ok()).toBeTruthy();
  const boundaries = (await boundaryResponse.json()) as {
    features: Array<{ properties: Record<string, unknown> }>;
  };
  const properties = boundaries.features[0]?.properties;
  if (!properties) throw new Error("The ward boundary API returned no source features.");
  const wardId = wardValue(properties, ["ward_id", "@id", "id"]);
  const wardName = wardValue(properties, ["ward_name", "name"]);
  if (!wardId || !wardName) {
    throw new Error("The first ward feature has no source identifier or display name.");
  }

  const search = page.getByRole("textbox", {
    name: "Search GHMC ward by name or identifier",
  });
  await search.fill(wardName);
  await page.getByRole("button").filter({ hasText: wardName }).first().click();
  await expect(page.getByText(`Ward ID: ${wardId}`)).toBeVisible();
  await expect(page.getByText("Loading optional PostGIS ward detail…")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Zoom to selected ward" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Zoom to selected ward" }).click();

  await expect(page.getByLabel("Map cursor coordinates")).toBeVisible();
  await expect(page.locator(".leaflet-control-scale")).toBeVisible();
  await page.getByRole("button", { name: "Reset map extent" }).click();
  await page.getByRole("button", { name: "Enter full screen map" }).click();
  await expect(
    page.getByRole("button", { name: "Exit full screen map" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Exit full screen map" }).click();
  await page.getByRole("button", { name: "Clear selected ward" }).click();
  await expect(page.getByText(`Ward ID: ${wardId}`)).toHaveCount(0);
  const performanceSession = await page.context().newCDPSession(page);
  await performanceSession.send("Performance.enable");
  const performanceMetrics = await performanceSession.send("Performance.getMetrics");
  const javascriptHeap = performanceMetrics.metrics.find(
    (metric) => metric.name === "JSHeapUsedSize",
  )?.value;
  expect(javascriptHeap).toBeGreaterThan(0);
  console.log(`Observed map JavaScript heap: ${javascriptHeap} bytes`);
  await performanceSession.detach();
  await saveScreenshot(page, testInfo, "gis-exploration.png");
});

test("exports retain GeoJSON metadata, CSV fields, and bounded GeoTIFF bytes", async ({
  page,
}) => {
  await page.goto("/heat-map");
  const boundariesResponse = await page.request.get(`${apiBaseUrl}/wards/boundaries`);
  const boundaries = (await boundariesResponse.json()) as {
    features: Array<{ properties: Record<string, unknown> }>;
  };
  const properties = boundaries.features[0]?.properties;
  if (!properties) throw new Error("The ward boundary API returned no source features.");
  const wardId = wardValue(properties, ["ward_id", "@id", "id"]);
  const wardName = wardValue(properties, ["ward_name", "name"]);
  if (!wardId || !wardName) {
    throw new Error("The ward boundary feature has no source identifier or display name.");
  }

  await page.getByRole("textbox", {
    name: "Search GHMC ward by name or identifier",
  }).fill(wardName);
  await page.getByRole("button").filter({ hasText: wardName }).first().click();
  await expect(page.getByText(`Ward ID: ${wardId}`)).toBeVisible();
  await expect(page.getByText("Loading optional PostGIS ward detail…")).toHaveCount(0);

  const wardDownloadEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download GHMC ward boundaries" }).click();
  const wardDownload = await wardDownloadEvent;
  expect(wardDownload.suggestedFilename()).toMatch(/\.geojson$/);
  const wardGeoJson = JSON.parse((await readDownload(wardDownload)).toString("utf8")) as {
    type: string;
    crs: { properties: { name: string } };
    features: unknown[];
  };
  expect(wardGeoJson.type).toBe("FeatureCollection");
  expect(wardGeoJson.crs.properties.name).toBe("EPSG:4326");
  expect(wardGeoJson.features).toHaveLength(145);

  const recommendationDownloadEvent = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Download visible recommendation GeoJSON" })
    .click();
  const recommendationDownload = await recommendationDownloadEvent;
  expect(recommendationDownload.suggestedFilename()).toMatch(/\.geojson$/);
  const recommendationGeoJson = JSON.parse(
    (await readDownload(recommendationDownload)).toString("utf8"),
  ) as {
    type: string;
    crs: { properties: { name: string } };
    description: string;
    features: unknown[];
  };
  expect(recommendationGeoJson.type).toBe("FeatureCollection");
  expect(recommendationGeoJson.crs.properties.name).toBe("EPSG:4326");
  expect(recommendationGeoJson.description).toMatch(/not confirmed available land parcels/i);

  const csvDownloadEvent = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Export selected ward statistics as CSV" })
    .click();
  const csvDownload = await csvDownloadEvent;
  expect(csvDownload.suggestedFilename()).toMatch(/\.csv$/);
  const csv = (await readDownload(csvDownload)).toString("utf8");
  expect(csv).toContain("# Coordinate reference system:");
  expect(csv).toContain(`"ward_id","ward_name"`);
  expect(csv).toContain(`"${wardId}"`);

  const rasterDownloadEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download bounded GeoTIFF" }).click();
  const rasterDownload = await rasterDownloadEvent;
  expect(rasterDownload.suggestedFilename()).toMatch(/\.tif$/);
  const raster = await readDownload(rasterDownload);
  expect(raster.length).toBeGreaterThan(100);
  expect(["II*\0", "MM\0*"]).toContain(
    raster.subarray(0, 4).toString("latin1"),
  );
});

test("recommendation page shows real evidence features and screening limitations", async ({
  page,
}, testInfo) => {
  await page.goto("/recommendations");
  await expect(
    page.getByRole("heading", { name: "Cooling recommendations" }),
  ).toBeVisible();
  await expect(page.getByText(/spatial features/)).toBeVisible();
  await expect(page.locator("article").first()).toBeVisible();
  await expect(
    page.getByText(/area totals are not parcel availability/i),
  ).toBeVisible();
  await expect(page.locator(".leaflet-container")).toBeVisible();
  await saveScreenshot(page, testInfo, "recommendations.png");
});

test("scenario filters return a precomputed map and raster without temperature reductions", async ({
  page,
}, testInfo) => {
  await page.goto("/simulation");
  await expect(
    page.getByRole("heading", { name: "Intervention scenario simulation" }),
  ).toBeVisible();
  await page.getByLabel("Filter by intervention type").selectOption("vegetation_increase");
  await page
    .getByLabel("Filter by requested percentage of eligible area")
    .selectOption("10");
  await expect(page.getByText("vegetation_increase_p10 · scenario map")).toBeVisible();
  await expect(
    page.getByRole("img", { name: "Before and after scenario map for vegetation_increase_p10" }),
  ).toBeVisible();
  await expect(
    page.getByText(/temperature reductions are therefore not calculated or displayed/i),
  ).toBeVisible();

  const raster = await page.request.get(
    `${apiBaseUrl}/intervention-scenarios/vegetation_increase_p10/raster?col_off=0&row_off=0&width=16&height=16`,
  );
  expect(raster.status()).toBe(200);
  expect(raster.headers()["content-type"]).toBe("image/tiff");
  expect(raster.headers()["x-raster-crs"]).toBe("EPSG:32644");
  expect(Number(raster.headers()["x-raster-width"])).toBe(16);
  await saveScreenshot(page, testInfo, "scenario-simulation.png");
});

test("all routes navigate and the mobile menu remains usable", async ({ page }) => {
  const routes = [
    ["/", "Urban heat intelligence"],
    ["/heat-map", "Interactive heat map"],
    ["/land-cover", "Land cover"],
    ["/susceptibility", "Heat susceptibility"],
    ["/recommendations", "Cooling recommendations"],
    ["/simulation", "Intervention scenario simulation"],
    ["/about", "About GREEN SHIELD"],
  ] as const;
  for (const [route, heading] of routes) {
    await page.goto(route);
    await expect(
      page.getByRole("heading", { name: heading, exact: true }),
    ).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await page.getByRole("link", { name: "Heat map", exact: true }).click();
  await expect(page).toHaveURL(/\/heat-map$/);
  await expect(
    page.getByRole("heading", { name: "Interactive heat map" }),
  ).toBeVisible();
});
