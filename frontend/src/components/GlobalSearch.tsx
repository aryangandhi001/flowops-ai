// One search box for customers, products, quotes, orders, tickets, invoices and refunds. Results
// are limited by the API to what the signed-in role may read. "/" focuses it from anywhere.
import { useQuery } from "@tanstack/react-query";
import { Building2, FileText, LifeBuoy, Package, Receipt, Search, ShoppingCart, Undo2, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, qs } from "../api/client";
import type { SearchHit } from "../api/types";
import { useDebounced } from "./DataTable";

const KIND: Record<string, { label: string; icon: LucideIcon; href: (key: string) => string }> = {
  company: { label: "Customers and companies", icon: Building2, href: (k) => `/customers/${k}` },
  product: { label: "Products", icon: Package, href: (k) => `/catalog?open=${encodeURIComponent(k)}` },
  quote: { label: "Quotes", icon: FileText, href: (k) => `/sales?tab=quotes&open=${k}` },
  order: { label: "Orders", icon: ShoppingCart, href: (k) => `/support?tab=orders&open=${k}` },
  ticket: { label: "Tickets", icon: LifeBuoy, href: (k) => `/support?tab=tickets&open=${k}` },
  invoice: { label: "Invoices", icon: Receipt, href: (k) => `/finance?tab=invoices&open=${k}` },
  refund: { label: "Refunds", icon: Undo2, href: (k) => `/finance?tab=refunds&open=${k}` },
};

export function GlobalSearch() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const q = useDebounced(text.trim(), 200);
  const results = useQuery({
    queryKey: ["search", q],
    queryFn: ({ signal }) => api.get<SearchHit[]>(`/search${qs({ q })}`, { signal }),
    enabled: q.length >= 2,
    staleTime: 15_000,
  });
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const target = e.target as HTMLElement;
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) {
        e.preventDefault();
        input.current?.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  const hits = results.data ?? [];
  function go(hit: SearchHit) {
    setOpen(false);
    setText("");
    navigate(KIND[hit.kind]?.href(hit.key) ?? "/");
  }
  let lastKind = "";
  return (
    <div className="global-search">
      <div className="search-input">
        <Search aria-hidden="true" />
        <input ref={input} className="input" type="search" placeholder="Search customers, orders, invoices…"
          aria-label="Search everything" role="combobox" aria-expanded={open && q.length >= 2} aria-controls="search-results"
          value={text} onFocus={() => setOpen(true)} onBlur={() => window.setTimeout(() => setOpen(false), 150)}
          onChange={(e) => { setText(e.target.value); setOpen(true); setActive(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, hits.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
            if (e.key === "Enter" && hits[active]) go(hits[active]!);
            if (e.key === "Escape") { setOpen(false); input.current?.blur(); }
          }} />
      </div>
      {open && q.length >= 2 && (
        <div className="search-results" id="search-results" role="listbox" aria-label="Search results">
          {results.isPending ? <div className="combo-empty">Searching…</div>
            : results.isError ? <div className="combo-empty">Search is unavailable right now.</div>
            : hits.length === 0 ? <div className="combo-empty">Nothing found for “{q}”.</div>
            : hits.map((h, i) => {
              const kind = KIND[h.kind];
              const header = h.kind !== lastKind ? <div className="group">{kind?.label ?? h.kind}</div> : null;
              lastKind = h.kind;
              const Icon = kind?.icon ?? Search;
              return (
                <div key={`${h.kind}-${h.key}`}>
                  {header}
                  <div className="search-hit" role="option" aria-selected={i === active}
                    onMouseDown={(e) => { e.preventDefault(); go(h); }} onMouseEnter={() => setActive(i)}>
                    <Icon aria-hidden="true" />
                    <div className="truncate"><div className="truncate">{h.label}</div>{h.detail && <div className="hit-sub truncate">{h.detail}</div>}</div>
                  </div>
                </div>
              );
            })}
        </div>
      )}
    </div>
  );
}
