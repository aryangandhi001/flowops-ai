import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthConfig } from "../api/types";

/** Server facts the UI adapts to: sign-in methods, version, payout mode, the business date. */
export function useAuthConfig() {
  return useQuery({ queryKey: ["auth-config"], queryFn: () => api.get<AuthConfig>("/auth/config"), staleTime: Infinity });
}

/** Manual payout mode (production): finance pays refunds from the bank and records the UTR. */
export function useManualPayouts(): boolean {
  return useAuthConfig().data?.payout_mode === "manual";
}
