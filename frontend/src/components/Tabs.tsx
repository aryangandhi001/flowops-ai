import { useSearchParams } from "react-router-dom";
import type { KeyboardEvent, ReactNode } from "react";

/** Tabs whose selection lives in the URL (?tab=), so a link or a reload keeps the view. */
export function Tabs<K extends string>({ tabs, children, param = "tab" }: {
  tabs: Record<K, ReactNode>; children: (tab: K) => ReactNode; param?: string;
}) {
  const keys = Object.keys(tabs) as K[];
  const [params, setParams] = useSearchParams();
  const fromUrl = params.get(param) as K | null;
  const tab = fromUrl && keys.includes(fromUrl) ? fromUrl : keys[0]!;
  function select(k: K) {
    const next = new URLSearchParams(params);
    next.set(param, k);
    next.delete("open");
    setParams(next, { replace: true });
  }
  function onKey(e: KeyboardEvent, i: number) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const next = keys[(i + (e.key === "ArrowRight" ? 1 : keys.length - 1)) % keys.length]!;
    select(next);
    document.getElementById(`tab-${next}`)?.focus();
  }
  return (
    <>
      <div className="tabs" role="tablist">
        {keys.map((k, i) => (
          <button key={k} id={`tab-${k}`} role="tab" type="button" className="tab" aria-selected={tab === k}
            tabIndex={tab === k ? 0 : -1} aria-controls={`panel-${k}`} onClick={() => select(k)} onKeyDown={(e) => onKey(e, i)}>
            {tabs[k]}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>{children(tab)}</div>
    </>
  );
}
