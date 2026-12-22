import { describe, expect, it } from "vitest";
import { codeName, formatMoney, moneyInText, policyName, timeUntil } from "../lib/format";

describe("formatting for people", () => {
  it("groups rupees the Indian way", () => {
    expect(formatMoney("144609.00")).toBe("₹1,44,609.00");
    expect(formatMoney("-6450.5")).toBe("-₹6,450.50");
    expect(formatMoney(null)).toBe("—");
  });

  it("formats the amounts inside policy text and nothing else", () => {
    expect(moneyInText("credit note 8000 exceeds the limit 5000.00")).toBe("credit note ₹8,000.00 exceeds the limit ₹5,000.00");
    expect(moneyInText("discount 14% exceeds the auto-approve limit 10%")).toBe("discount 14% exceeds the auto-approve limit 10%");
    expect(moneyInText("refund on INV-1006 for ORD-1004 by 2026-10-20")).toBe("refund on INV-1006 for ORD-1004 by 2026-10-20");
    expect(moneyInText("amount 12.50 exceeds the refundable balance 0.00")).toBe("amount ₹12.50 exceeds the refundable balance ₹0.00");
    expect(moneyInText(null)).toBe("");
  });

  it("names policies and error codes in words", () => {
    expect(policyName("finance.credit_note_auto_approve_limit_inr@1")).toBe("Credit note auto-approve limit (v1)");
    expect(policyName("sales.discount_hard_cap_pct@2")).toBe("Discount hard cap (v2)");
    expect(codeName("APPROVAL_REQUIRED")).toBe("Approval required");
  });

  it("says how long until the demo's reset", () => {
    const now = new Date("2026-12-22T10:00:00Z");
    expect(timeUntil("2026-12-22T12:05:30Z", now)).toBe("in 2 h 5 min");
    expect(timeUntil("2026-12-22T12:00:00Z", now)).toBe("in 2 h");
    expect(timeUntil("2026-12-22T10:40:00Z", now)).toBe("in 40 min");
    expect(timeUntil("2026-12-22T10:00:20Z", now)).toBe("in under a minute");
    expect(timeUntil(null, now)).toBe("—");
  });
});
