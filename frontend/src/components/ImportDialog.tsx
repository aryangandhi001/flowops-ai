// Spreadsheet import: download a template, choose the CSV, see every row checked, then import.
// Nothing is written unless every row is valid (the API imports all rows or none).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileSpreadsheet, Upload } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { api } from "../api/client";
import type { ImportPreview } from "../api/types";
import { ErrorAlert } from "./errors";
import { useAction } from "./forms";
import { Dialog } from "./overlays";
import { formatMoney } from "../lib/format";
import { Button } from "./ui";

export function ImportDialog({ open, onClose, kind, title, template, templateName, invalidate, help, allowSimilarOption }: {
  open: boolean; onClose: () => void; kind: "products" | "companies" | "opening_invoices"; title: string; template: string; templateName: string;
  invalidate: readonly string[]; help: string; allowSimilarOption?: boolean;
}) {
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [csv, setCsv] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [drag, setDrag] = useState(false);
  const [allowSimilar, setAllowSimilar] = useState(false);
  const [tooBig, setTooBig] = useState(false);
  const base = kind === "products" ? "/catalog/products/import" : kind === "companies" ? "/companies/import" : "/finance/invoices/import";
  const preview = useMutation({
    // Literal paths, so the UI-contract test can check every route exists.
    mutationFn: (body: { csv: string; allow_similar: boolean }) => (kind === "products"
      ? api.post<ImportPreview>("/catalog/products/import/preview", body)
      : kind === "companies"
        ? api.post<ImportPreview>("/companies/import/preview", body)
        : api.post<ImportPreview>("/finance/invoices/import/preview", body)),
  });
  const commit = useAction<{ csv: string; allow_similar: boolean }>(base, {
    invalidate, toastErrors: false,
    successTitle: () => (kind === "products" ? "Products imported" : kind === "companies" ? "Companies imported" : "Open invoices imported"),
    onDone: () => { reset(); onClose(); for (const k of invalidate) void client.invalidateQueries({ queryKey: [k] }); },
  });

  function reset() {
    setTooBig(false);
    setCsv(null);
    setFileName("");
    preview.reset();
    commit.reset();
  }

  async function load(file: File | undefined) {
    if (!file) return;
    setTooBig(file.size > 900_000);
    if (file.size > 900_000) {
      preview.reset();
      setFileName(file.name);
      setCsv(null);
      return;
    }
    const text = await file.text();
    setCsv(text);
    setFileName(file.name);
    preview.mutate({ csv: text, allow_similar: allowSimilar });
  }

  function downloadTemplate() {
    const url = URL.createObjectURL(new Blob([template], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = templateName;
    a.click();
    URL.revokeObjectURL(url);
  }

  const p = preview.data;
  const ready = p && p.problems.length === 0 && csv;
  return (
    <Dialog open={open} onClose={() => { reset(); onClose(); }} title={title} wide>
      <div className="stack" style={{ marginTop: 16 }}>
        <p className="muted">{help}</p>
        <div className="row">
          <Button variant="secondary" size="sm" icon={Download} onClick={downloadTemplate}>Download template</Button>
          <span className="small muted">Save your spreadsheet as CSV (UTF-8). Columns can be in any order.</span>
        </div>
        <div className={`upload-zone ${drag ? "drag" : ""}`}
          onDragOver={(e: DragEvent) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e: DragEvent) => { e.preventDefault(); setDrag(false); void load(e.dataTransfer.files[0]); }}>
          <FileSpreadsheet size={28} style={{ color: "var(--brand-600)" }} aria-hidden="true" />
          <p style={{ marginTop: 8 }}>{fileName ? <strong>{fileName}</strong> : "Drag a CSV file here, or"}</p>
          <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={(e) => void load(e.target.files?.[0])} aria-label="Choose a CSV file" />
          <Button variant="secondary" size="sm" icon={Upload} style={{ marginTop: 8 }} onClick={() => input.current?.click()}>
            {fileName ? "Choose another file" : "Choose a file"}
          </Button>
        </div>
        {allowSimilarOption && (
          <label className="checkbox">
            <input type="checkbox" checked={allowSimilar} onChange={(e) => {
              setAllowSimilar(e.target.checked);
              if (csv) preview.mutate({ csv, allow_similar: e.target.checked });
            }} />
            Names that look similar to existing companies are different companies
          </label>
        )}
        {tooBig && <div className="alert warning" role="alert"><div><div className="alert-title">This file is too large</div><div className="alert-text">Split it into files of at most 2,000 rows (about 900 KB) and import them one after another.</div></div></div>}
        {preview.isPending && <p className="muted">Checking every row…</p>}
        {preview.isError && <ErrorAlert error={preview.error} />}
        {p && (
          p.problems.length === 0 ? (
            <div className="alert success" role="status">
              <CheckCircle2 aria-hidden="true" />
              <div>
                <div className="alert-title">{p.rows === 1 ? "The row is ready to import" : `All ${p.rows} rows are ready to import`}</div>
                <div className="alert-text">{Object.entries(p.summary).map(([k, v]) => (k === "to_collect_rupees" ? `${formatMoney(String(v))} to collect` : `${String(v)} ${k.replaceAll("_", " ")}`)).join(" · ")}</div>
              </div>
            </div>
          ) : (
            <div className="stack-sm">
              <div className="alert warning" role="alert">
                <div>
                  <div className="alert-title">{p.problems.length} of {p.rows} row{p.rows === 1 ? "" : "s"} need{p.problems.length === 1 ? "s" : ""} fixing</div>
                  <div className="alert-text">Fix them in the spreadsheet and choose the file again. Nothing has been imported.</div>
                </div>
              </div>
              <div className="table-wrap" style={{ maxHeight: 260, overflow: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
                <table className="data">
                  <thead><tr><th>Row</th><th>Record</th><th>Problem</th></tr></thead>
                  <tbody>{p.problems.map((x) => <tr key={x.row}><td className="num">{x.row}</td><td>{x.key}</td><td>{x.errors.join("; ")}</td></tr>)}</tbody>
                </table>
              </div>
            </div>
          )
        )}
        {commit.error ? <ErrorAlert error={commit.error} /> : null}
        <div className="form-actions">
          <Button variant="secondary" onClick={() => { reset(); onClose(); }}>Cancel</Button>
          <Button disabled={!ready} loading={commit.isPending} onClick={() => csv && commit.mutate({ csv, allow_similar: allowSimilar })}>
            {p ? `Import ${p.rows} row${p.rows === 1 ? "" : "s"}` : "Import"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
