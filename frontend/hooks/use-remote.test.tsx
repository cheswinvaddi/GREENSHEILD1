import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { useRemote } from "@/hooks/use-remote";

const pendingLoader = jest.fn((signal: AbortSignal) => {
  void signal;
  return new Promise<string>(() => {});
});

function RemoteHarness() {
  const [enabled, setEnabled] = useState(true);
  const state = useRemote(pendingLoader, enabled);
  return (
    <div>
      <button onClick={() => setEnabled(false)} type="button">
        Disable request
      </button>
      <span>{state.loading ? "Loading" : "Ready"}</span>
    </div>
  );
}

describe("useRemote request lifecycle", () => {
  beforeEach(() => pendingLoader.mockClear());

  it("aborts an in-flight request when its component is disabled", () => {
    render(<RemoteHarness />);
    const signal = pendingLoader.mock.calls[0][0];

    fireEvent.click(screen.getByRole("button", { name: "Disable request" }));

    expect(signal.aborted).toBe(true);
  });
});
