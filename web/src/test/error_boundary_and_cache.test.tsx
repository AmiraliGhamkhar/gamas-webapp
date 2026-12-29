import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { invalidateAsyncCache, useAsync } from "../lib/useAsync";

function Boom({ message }: { message: string }): JSX.Element {
  throw new Error(message);
}

function CachedProbe({
  loader,
  cacheKey,
}: {
  loader: () => Promise<string>;
  cacheKey: string;
}) {
  const state = useAsync(loader, [cacheKey], { cacheKey, ttlMs: 60_000 });
  if (state.loading) return <div>loading</div>;
  return <div>{state.data}</div>;
}

describe("ErrorBoundary", () => {
  it("catches runtime errors and recovers on retry", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    let shouldThrow = true;

    function Flaky() {
      if (shouldThrow) throw new Error("unexpected render crash");
      return <div>recovered</div>;
    }

    render(
      <ErrorBoundary scope="route">
        <Flaky />
      </ErrorBoundary>,
    );

    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("خطایی در نمایش این صفحه رخ داد")).toBeTruthy();

    shouldThrow = false;
    await user.click(screen.getByRole("button", { name: "تلاش مجدد" }));
    expect(screen.getByText("recovered")).toBeTruthy();
    spy.mockRestore();
  });

  it("shows update-ready Persian UI on Vite ChunkLoadError", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <ErrorBoundary scope="route">
        <Boom message="Failed to fetch dynamically imported module: /assets/WalletPage.js" />
      </ErrorBoundary>,
    );

    expect(screen.getByText("نسخهٔ تازهٔ گاماس آماده است")).toBeTruthy();
    expect(screen.getByRole("button", { name: "بارگذاری دوبارهٔ صفحه" })).toBeTruthy();
    spy.mockRestore();
  });
});

describe("useAsync SWR cache", () => {
  it("reuses fresh cached data across mounts and clears on invalidateAsyncCache", async () => {
    invalidateAsyncCache();
    const loader = vi.fn().mockResolvedValue("fresh-value");

    const first = render(<CachedProbe loader={loader} cacheKey="probe:1" />);
    expect(await screen.findByText("fresh-value")).toBeTruthy();
    expect(loader).toHaveBeenCalledTimes(1);
    first.unmount();

    const second = render(<CachedProbe loader={loader} cacheKey="probe:1" />);
    expect(screen.getByText("fresh-value")).toBeTruthy();
    expect(loader).toHaveBeenCalledTimes(1);
    second.unmount();

    invalidateAsyncCache("probe:");
    render(<CachedProbe loader={loader} cacheKey="probe:1" />);
    expect(await screen.findByText("fresh-value")).toBeTruthy();
    expect(loader).toHaveBeenCalledTimes(2);
  });
});
