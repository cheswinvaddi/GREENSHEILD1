import { render, screen, waitFor } from "@testing-library/react";
import { AppShell } from "@/components/app-shell";

jest.mock("next/navigation", () => ({
  usePathname: () => "/heat-map",
}));

describe("application navigation", () => {
  beforeEach(() => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        status: "ok",
        api_version: "1",
        data_directory_configured: true,
      }),
    }) as jest.Mock;
  });

  it("renders every project page link and marks the active page", async () => {
    render(
      <AppShell>
        <p>Page content</p>
      </AppShell>,
    );

    await waitFor(() =>
      expect(screen.getByText("Project API online")).toBeInTheDocument(),
    );
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Heat map" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Land cover" })).toHaveAttribute(
      "href",
      "/land-cover",
    );
    expect(screen.getByRole("link", { name: "Susceptibility" })).toHaveAttribute(
      "href",
      "/susceptibility",
    );
    expect(screen.getByRole("link", { name: "Recommendations" })).toHaveAttribute(
      "href",
      "/recommendations",
    );
    expect(screen.getByRole("link", { name: "Scenario simulation" })).toHaveAttribute(
      "href",
      "/simulation",
    );
    expect(screen.getByRole("link", { name: "About the project" })).toHaveAttribute(
      "href",
      "/about",
    );
    expect(screen.getByText("Page content")).toBeInTheDocument();
  });
});
