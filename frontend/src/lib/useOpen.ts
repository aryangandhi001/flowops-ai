import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, qs } from "../api/client";
import type { Page } from "../api/types";

/** The record a page shows in its drawer lives in the URL (?open=ORD-1004), so links from search,
 *  the company page or a toast open it directly. */
export function useOpenParam() {
  const [params, setParams] = useSearchParams();
  return {
    open: params.get("open"),
    set(value: string | null) {
      const next = new URLSearchParams(params);
      if (value) next.set("open", value); else next.delete("open");
      setParams(next, { replace: true });
    },
  };
}

/** Find one row of a searchable list by its number (for a deep link without a detail endpoint). */
export function useRowByNumber<T>(path: string, number: string | null, key: (row: T) => string) {
  return useQuery({
    queryKey: [path, "by-number", number],
    enabled: Boolean(number),
    queryFn: async () => (await api.get<Page<T>>(`${path}${qs({ q: number, limit: 5 })}`)).items.find((r) => key(r) === number) ?? null,
  });
}
