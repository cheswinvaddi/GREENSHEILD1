import type { GeoFeatureCollection } from "@/types/api";
import {
  boundsForGeometry,
  csvExportContent,
  geoJsonExportPayload,
} from "@/lib/export";

const metadata = {
  name: "Ward data",
  description: "Existing source features only.",
  coordinateReferenceSystem: "EPSG:4326",
};

describe("GIS exports", () => {
  it("adds a dataset description and CRS to GeoJSON without changing features", () => {
    const collection: GeoFeatureCollection = {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: { type: "Point", coordinates: [78.4, 17.3] },
          properties: { ward_id: "WARD-1" },
        },
      ],
    };

    const payload = geoJsonExportPayload(collection, metadata);
    expect(payload.name).toBe("Ward data");
    expect(payload.description).toBe("Existing source features only.");
    expect(payload.crs.properties.name).toBe("EPSG:4326");
    expect(payload.features).toEqual(collection.features);
  });

  it("writes CSV descriptions, CRS, null values, and escaped cells", () => {
    const csv = csvExportContent(
      [{ ward_name: 'Ward "A"', missing_value: null, imported_text: "=1+1" }],
      metadata,
    );

    expect(csv).toContain("# Coordinate reference system: EPSG:4326");
    expect(csv).toContain('"Ward ""A"""');
    expect(csv).toContain('"missing_value"');
    expect(csv).toContain("\"'=1+1\"");
  });

  it("calculates a bounding rectangle from existing ward geometry", () => {
    expect(
      boundsForGeometry({
        type: "Polygon",
        coordinates: [
          [
            [78.3, 17.2],
            [78.6, 17.2],
            [78.6, 17.5],
            [78.3, 17.2],
          ],
        ],
      }),
    ).toEqual({ west: 78.3, south: 17.2, east: 78.6, north: 17.5 });
  });
});
