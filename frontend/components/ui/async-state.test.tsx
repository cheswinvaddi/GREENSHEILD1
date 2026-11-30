import { render, screen } from "@testing-library/react";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/async-state";

describe("asynchronous view states", () => {
  it("renders a labelled loading status", () => {
    render(<LoadingState label="Loading project summary" />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading project summary");
  });

  it("renders API errors accessibly", () => {
    render(<ErrorState message="The API is unavailable." />);
    expect(screen.getByRole("alert")).toHaveTextContent("The API is unavailable.");
  });

  it("renders an explicit empty state", () => {
    render(<EmptyState title="No scenes" description="No acquisition dates were returned." />);
    expect(screen.getByText("No scenes")).toBeInTheDocument();
    expect(screen.getByText("No acquisition dates were returned.")).toBeInTheDocument();
  });
});
