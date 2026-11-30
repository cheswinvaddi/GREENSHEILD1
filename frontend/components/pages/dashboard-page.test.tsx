import { render, screen } from "@testing-library/react";
import { DashboardPage } from "@/components/pages/dashboard-page";
import { api } from "@/lib/api";

jest.mock("@/lib/api", () => ({
  api: {
    dashboardSummary: jest.fn(),
    acquisitions: jest.fn(),
    hotspotInfo: jest.fn(),
  },
}));

const apiMock = api as jest.Mocked<typeof api>;

describe("dashboard API states", () => {
  beforeEach(() => {
    apiMock.dashboardSummary.mockReset();
    apiMock.acquisitions.mockReset();
    apiMock.hotspotInfo.mockReset();
  });

  it("shows a loading state while the summary request is pending", () => {
    apiMock.dashboardSummary.mockReturnValue(new Promise(() => {}));
    apiMock.acquisitions.mockReturnValue(new Promise(() => {}));

    render(<DashboardPage />);

    expect(screen.getByText("Loading project summary from the analysis API…")).toBeInTheDocument();
  });

  it("shows the backend error instead of fabricated dashboard statistics", async () => {
    apiMock.dashboardSummary.mockRejectedValue(new Error("Summary product unavailable."));
    apiMock.acquisitions.mockReturnValue(new Promise(() => {}));

    render(<DashboardPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Summary product unavailable.",
    );
    expect(screen.queryByText("145")).not.toBeInTheDocument();
  });
});
