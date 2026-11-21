import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, qs, setToken } from "../api/client";
import { Money } from "../components/states";
import { mockFetch } from "./render";

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends the bearer token, and an idempotency key only on writes", async () => {
    setToken("tok");
    const calls = mockFetch({ status: 200, body: { ok: 1 } }, { status: 201, body: { ok: 2 } });
    await api.get("/x");
    await api.post("/y", { a: 1 });
    const [get, post] = calls.map((c) => c.init.headers as Record<string, string>);
    expect(get?.Authorization).toBe("Bearer tok");
    expect(get?.["Idempotency-Key"]).toBeUndefined();
    expect(post?.["Idempotency-Key"]).toBeDefined();
  });

  it("turns a problem+json body into an ApiError with code and detail", async () => {
    mockFetch({ status: 422, body: { code: "POLICY_DENIED", detail: "outside the return window" } });
    const error = await api.post("/finance/refunds", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 422, code: "POLICY_DENIED", detail: "outside the return window" });
  });

  it("reports an unreachable API as a network error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api.get("/x")).rejects.toMatchObject({ status: 0, code: "NETWORK_ERROR" });
  });

  it("builds query strings from defined values only", () => {
    expect(qs({ a: 1, b: undefined, c: null, d: "", e: "x y" })).toBe("?a=1&e=x+y");
    expect(qs({})).toBe("");
  });
});

describe("money", () => {
  it.each([
    ["14160.00", "₹14,160.00"], ["141600.00", "₹1,41,600.00"], ["999.50", "₹999.50"],
    ["10000000.00", "₹1,00,00,000.00"], ["-50.00", "-₹50.00"],
  ])("formats %s as %s without parsing it into a float", (value, shown) => {
    render(<Money value={value} />);
    expect(screen.getByText(shown)).toBeInTheDocument();
  });
});
