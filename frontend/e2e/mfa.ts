// Two-step sign-in in the browser tests: compute the authenticator app's code (RFC 6238, SHA-1,
// 6 digits, 30 s) from a base32 secret, and enter it when the sign-in page asks for one.
// The server refuses a code whose 30 s step was already used (by the smoke test or an earlier
// sign-in), so a refused code is retried with the next step.
import { createHmac } from "node:crypto";
import { expect, type Page } from "@playwright/test";

function base32Decode(text: string): Uint8Array {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const clean = text.toUpperCase().replace(/[^A-Z2-7]/g, "");
  const bytes: number[] = [];
  let bits = 0;
  let value = 0;
  for (const ch of clean) {
    value = (value << 5) | alphabet.indexOf(ch);
    bits += 5;
    if (bits >= 8) {
      bytes.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return new Uint8Array(bytes);
}

export function totp(secret: string, step: number): string {
  const counter = new Uint8Array(8);
  let n = step;
  for (let i = 7; i >= 0; i -= 1) { counter[i] = n & 0xff; n = Math.floor(n / 256); }
  const digest = createHmac("sha1", base32Decode(secret)).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const value = ((digest[offset] & 0x7f) << 24) | (digest[offset + 1] << 16) | (digest[offset + 2] << 8) | digest[offset + 3];
  return String(value % 1_000_000).padStart(6, "0");
}

const lastStep = new Map<string, number>();

/** Record that a code for ``step`` was used (e.g. to confirm the set-up), so it is not reused. */
export function noteUsed(secret: string, step: number) {
  lastStep.set(secret, Math.max(step, lastStep.get(secret) ?? -1));
}

/** Enter a fresh code on the "Two-step sign-in" form (it must be showing). */
export async function enterCode(page: Page, secret: string) {
  const form = page.getByRole("form", { name: "Two-step sign-in" });
  await expect(form).toBeVisible();
  for (let attempt = 0; attempt < 3; attempt += 1) {
    let step = Math.floor(Date.now() / 30_000);
    const last = lastStep.get(secret) ?? -1;
    if (step <= last) {
      await page.waitForTimeout((last + 1) * 30_000 - Date.now() + 300);
      step = last + 1;
    }
    lastStep.set(secret, step);
    await form.getByLabel("6-digit code").fill(totp(secret, step));
    await form.getByRole("button", { name: "Verify" }).click();
    const done = await form.waitFor({ state: "detached", timeout: 8_000 }).then(() => true, () => false);
    if (done) return;
  }
  throw new Error("the two-step sign-in code was refused three times");
}

/** After "Sign in" was clicked: when the server asks for a code, enter one. */
export async function finishSignIn(page: Page, secret: string | undefined) {
  const codeStep = page.getByRole("heading", { name: "Two-step sign-in" });
  const signedIn = page.getByRole("complementary", { name: "Main navigation" });
  const setUp = page.getByRole("heading", { name: "Set up two-step sign-in" });
  await expect(codeStep.or(signedIn).or(setUp)).toBeVisible();
  if (await codeStep.isVisible()) {
    if (!secret) throw new Error("this account uses two-step sign-in: set E2E_ADMIN_TOTP_SECRET");
    await enterCode(page, secret);
  }
}

/** The set-up page shows the secret as text in groups of four; read it back for codes. */
export async function readSetupSecret(page: Page): Promise<string> {
  const text = await page.locator(".secret-key").innerText();
  return text.replace(/\s/g, "");
}
