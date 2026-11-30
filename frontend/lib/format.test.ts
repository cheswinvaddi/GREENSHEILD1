import {
  formatArea,
  formatDate,
  formatNumber,
  formatPercent,
  formatTemperature,
} from "@/lib/format";

describe("project data formatting", () => {
  it("formats finite values with appropriate units", () => {
    expect(formatArea(12.345)).toBe("12.35 km²");
    expect(formatPercent(12.34)).toBe("12.3%");
    expect(formatTemperature(41.26)).toBe("41.3°C");
  });

  it("uses an unavailable state for missing or non-finite numbers", () => {
    expect(formatNumber(null)).toBe("Unavailable");
    expect(formatArea(Number.NaN)).toBe("Unavailable");
    expect(formatPercent(undefined)).toBe("Unavailable");
  });

  it("formats date-only values consistently in UTC", () => {
    expect(formatDate("2025-05-08")).toBe("8 May 2025");
    expect(formatDate("not-a-date")).toBe("Unavailable");
  });
});
