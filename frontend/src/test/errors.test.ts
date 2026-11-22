import { describe, expect, it } from "vitest";
import { ApiError, retryDelay, shouldRetry } from "../api/client";
import { describeError } from "../lib/errors";

const err = (status: number, code = "X", retryAfter: number | null = null) =>
  new ApiError(status, code, "", {}, "req-1", retryAfter);

describe("error experience (gap P14)", () => {
  it("says which kind of unavailability it is and when to try again", () => {
    expect(describeError(err(503, "OVERLOADED", 5))).toMatchObject({ title: "FlowOps is busy right now", retryable: true });
    expect(describeError(err(503, "OVERLOADED", 5)).message).toContain("Try again in 5 s");
    expect(describeError(err(503, "SERVICE_UNAVAILABLE", 10)).title).toBe("FlowOps is restarting");
    expect(describeError(err(502)).title).toBe("FlowOps is restarting");
    expect(describeError(err(503, "DEPENDENCY_UNAVAILABLE", 5)).message).toContain("Your data is safe");
    expect(describeError(err(429, "RATE_LIMITED", 12)).message).toContain("wait 12 s");
  });

  it("keeps the reference for support", () => {
    expect(describeError(err(500, "INTERNAL_ERROR"))).toMatchObject({ code: "INTERNAL_ERROR", requestId: "req-1", retryable: true });
  });

  it("retries reads on transient failures only, honouring Retry-After", () => {
    expect(shouldRetry(0, err(503, "OVERLOADED", 5))).toBe(true);
    expect(shouldRetry(0, err(429))).toBe(true);
    expect(shouldRetry(0, err(0))).toBe(true);
    expect(shouldRetry(3, err(503))).toBe(false);          // at most three tries
    for (const s of [400, 401, 403, 404, 409, 422]) expect(shouldRetry(0, err(s))).toBe(false);
    expect(retryDelay(0, err(503, "OVERLOADED", 5))).toBe(5000);
    expect(retryDelay(0, err(503, "OVERLOADED", 300))).toBe(30000);   // capped
    expect(retryDelay(2, err(503))).toBe(4000);                       // backoff without a hint
  });
});
