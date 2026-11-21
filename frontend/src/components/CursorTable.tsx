import { useInfiniteQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api, qs } from "../api/client";
import type { Page } from "../api/types";
import { Empty, ErrorBox, Loading } from "./states";

export type Column<T> = { header: string; cell: (row: T) => ReactNode; className?: string };

/** A newest-first list read page by page with the API's keyset cursor. */
export function CursorTable<T>({
  path,
  params = {},
  columns,
  rowKey,
  empty = "Nothing here yet.",
}: {
  path: string;
  params?: Record<string, string | undefined>;
  columns: Column<T>[];
  rowKey: (row: T) => string | number;
  empty?: string;
}) {
  const query = useInfiniteQuery({
    queryKey: [path, params],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api.get<Page<T>>(`${path}${qs({ ...params, cursor: pageParam, limit: 50 })}`),
    getNextPageParam: (last) => last.next_cursor,
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <ErrorBox error={query.error} />;
  const rows = query.data.pages.flatMap((p) => p.items);
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <>
      <table>
        <thead>
          <tr>{columns.map((c) => <th key={c.header}>{c.header}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((c) => <td key={c.header} className={c.className}>{c.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      {query.hasNextPage && (
        <button className="secondary" onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
          {query.isFetchingNextPage ? "Loading…" : "Older"}
        </button>
      )}
    </>
  );
}
