// A list read page by page with the API's keyset cursor, with search, filters, row selection,
// skeleton loading, empty and error states. On phones each row becomes a stacked card.
import { useInfiniteQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, qs } from "../api/client";
import type { Page } from "../api/types";
import { ErrorAlert, NoResults } from "./errors";
import { Button, EmptyState, LoadingRows } from "./ui";

export type Column<T> = {
  header: string;
  cell: (row: T) => ReactNode;
  className?: string;
  /** The row's main cell: larger on phones, no label. */
  primary?: boolean;
  align?: "right";
};

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function DataTable<T>({
  path, params = {}, columns, rowKey, onRowClick, searchPlaceholder, filters, empty, emptyTitle = "Nothing here yet",
  emptyAction, label, pageSize = 25,
}: {
  path: string;
  params?: Record<string, string | boolean | undefined>;
  columns: Column<T>[];
  rowKey: (row: T) => string | number;
  onRowClick?: (row: T) => void;
  /** Show a search box (sent as ?q=). */
  searchPlaceholder?: string;
  filters?: ReactNode;
  empty?: ReactNode;
  emptyTitle?: string;
  emptyAction?: ReactNode;
  label: string;
  pageSize?: number;
}) {
  const [text, setText] = useState("");
  const q = useDebounced(text.trim());
  const query = useInfiniteQuery({
    queryKey: [path, params, q],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api.get<Page<T>>(`${path}${qs({ ...params, q: searchPlaceholder ? q : undefined, cursor: pageParam, limit: pageSize })}`, { signal }),
    getNextPageParam: (last) => last.next_cursor,
  });
  const rows = query.data?.pages.flatMap((p) => p.items) ?? [];
  const filtering = Boolean(q) || Object.values(params).some((v) => v !== undefined && v !== "");
  return (
    <section className="card" aria-label={label}>
      {(searchPlaceholder || filters) && (
        <div className="toolbar">
          {searchPlaceholder && (
            <div className="search-input">
              <Search aria-hidden="true" />
              <input className="input" type="search" value={text} onChange={(e) => setText(e.target.value)}
                placeholder={searchPlaceholder} aria-label={searchPlaceholder} />
            </div>
          )}
          {filters}
        </div>
      )}
      {query.isPending ? <LoadingRows rows={6} label={`Loading ${label.toLowerCase()}`} />
        : query.isError ? <div style={{ padding: 16 }}><ErrorAlert error={query.error} onRetry={() => void query.refetch()} /></div>
        : rows.length === 0 ? (filtering ? <NoResults>No {label.toLowerCase()} match these filters.</NoResults>
          : <EmptyState title={emptyTitle} action={emptyAction}>{empty}</EmptyState>)
        : (
          <>
            <div className="table-wrap">
              <table className="data stack-mobile">
                <thead>
                  <tr>{columns.map((c) => <th key={c.header} className={c.align === "right" ? "right" : undefined}>{c.header}</th>)}</tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={rowKey(row)} className={onRowClick ? "clickable" : undefined}
                      tabIndex={onRowClick ? 0 : undefined}
                      onClick={onRowClick ? () => onRowClick(row) : undefined}
                      onKeyDown={onRowClick ? (e) => { if (e.key === "Enter") onRowClick(row); } : undefined}>
                      {columns.map((c) => (
                        <td key={c.header} data-label={c.header}
                          className={[c.primary ? "primary-cell" : "", c.align === "right" ? "right" : "", c.className ?? ""].join(" ").trim() || undefined}>
                          {c.cell(row)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {query.hasNextPage && (
              <div className="table-footer">
                <Button variant="secondary" size="sm" onClick={() => void query.fetchNextPage()} loading={query.isFetchingNextPage}>
                  Load more
                </Button>
              </div>
            )}
          </>
        )}
    </section>
  );
}

export function FilterSelect({ label, value, onChange, options }: {
  label: string; value: string; onChange: (v: string) => void; options: [string, string][];
}) {
  return (
    <select className="select select-sm" style={{ width: "auto" }} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}
