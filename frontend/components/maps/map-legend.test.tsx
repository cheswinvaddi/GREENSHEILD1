import { render, screen } from "@testing-library/react";
import { MapLegend } from "@/components/maps/map-legend";

describe("map legend", () => {
  it("renders the susceptibility classes with their labels", () => {
    render(<MapLegend layer="susceptibility" />);
    expect(screen.getByText("Very Low")).toBeInTheDocument();
    expect(screen.getByText("Moderate")).toBeInTheDocument();
    expect(screen.getByText("Very High")).toBeInTheDocument();
  });

  it("explains that the LST stretch is window-relative", () => {
    render(<MapLegend layer="lst" />);
    expect(
      screen.getByText(/recalculated for each visible window/i),
    ).toBeInTheDocument();
  });
});
