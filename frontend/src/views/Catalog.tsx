import { useQuery } from "@tanstack/react-query";
import { Package, Plus, Upload } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, qs } from "../api/client";
import type { Page, ProductRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, FilterSelect } from "../components/DataTable";
import { ErrorAlert } from "../components/errors";
import { Field, useAction } from "../components/forms";
import { ImportDialog } from "../components/ImportDialog";
import { Drawer } from "../components/overlays";
import { Button, Money, PageHeader, StatusPill, When } from "../components/ui";

const TEMPLATE = "sku,name,unit_price,is_physical\nSCN-2000,Handheld barcode scanner,14500.00,yes\nLIC-STD-ANNUAL,Standard licence (per seat per year),4500.00,no\n";

function ProductDrawer({ product, onClose }: { product: ProductRow | null; onClose: () => void }) {
  const editing = product !== null;
  const [sku, setSku] = useState(product?.sku ?? "");
  const [name, setName] = useState(product?.name ?? "");
  const [price, setPrice] = useState(product?.unit_price ?? "");
  const [physical, setPhysical] = useState(product?.is_physical ?? false);
  const [active, setActive] = useState(product?.is_active ?? true);
  const create = useAction<Record<string, unknown>>("/catalog/products", { invalidate: ["/catalog/products"], toastErrors: false, onDone: onClose, successTitle: () => `${sku.toUpperCase()} added to the catalog` });
  const update = useAction<Record<string, unknown>>(`/catalog/products/${encodeURIComponent(product?.sku ?? "")}`, { method: "patch", invalidate: ["/catalog/products"], toastErrors: false, onDone: onClose, successTitle: () => `${product?.sku} updated` });
  const action = editing ? update : create;
  const e = action.fieldErrors;
  function submit() {
    if (editing) {
      const changes: Record<string, unknown> = {};
      if (name !== product.name) changes.name = name;
      if (price !== product.unit_price) changes.unit_price = price;
      if (physical !== product.is_physical) changes.is_physical = physical;
      if (active !== product.is_active) changes.is_active = active;
      update.mutate(changes);
    } else {
      create.mutate({ sku: sku.trim().toUpperCase(), name: name.trim(), unit_price: price.trim(), is_physical: physical });
    }
  }
  return (
    <Drawer open onClose={onClose} eyebrow="Catalog" title={editing ? product.name : "Add a product"}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="product-form" loading={action.isPending}>{editing ? "Save changes" : "Add product"}</Button></>}>
      <form id="product-form" className="stack" onSubmit={(ev) => { ev.preventDefault(); submit(); }}>
        <Field label="SKU" error={e.sku} hint={editing ? "The SKU can't change; deactivate the product and add a new one instead." : "Letters, digits, '.', '_' or '-', e.g. SCN-2000-BLK."}>
          {(id, d) => <input id={id} aria-describedby={d} value={sku} onChange={(ev) => setSku(ev.target.value.toUpperCase())} disabled={editing} required pattern="^[A-Z0-9][A-Z0-9._\-]{1,39}$" />}
        </Field>
        <Field label="Name" error={e.name}>
          {(id, d) => <input id={id} aria-describedby={d} value={name} onChange={(ev) => setName(ev.target.value)} required minLength={2} maxLength={200} />}
        </Field>
        <Field label="Unit price (₹, before GST)" error={e.unit_price} hint={editing ? "New quotes use the new price; existing quotes and orders keep theirs." : undefined}>
          {(id, d) => <input id={id} aria-describedby={d} value={price} onChange={(ev) => setPrice(ev.target.value)} required inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" />}
        </Field>
        <label className="checkbox"><input type="checkbox" checked={physical} onChange={(ev) => setPhysical(ev.target.checked)} />Physical item (shipped; can be replaced or returned)</label>
        {editing && <label className="checkbox"><input type="checkbox" checked={active} onChange={(ev) => setActive(ev.target.checked)} />Active (can be quoted)</label>}
        {action.error ? <ErrorAlert error={action.error} /> : null}
      </form>
    </Drawer>
  );
}

export function Catalog() {
  const { user } = useAuth();
  const manage = Boolean(user?.permissions.includes("catalog.manage"));
  const [params, setParams] = useSearchParams();
  const [active, setActive] = useState("true");
  const [selected, setSelected] = useState<ProductRow | null>(null);
  const [importing, setImporting] = useState(false);
  const adding = params.get("new") === "1";
  const openSku = params.get("open");
  const deepLinked = useQuery({
    queryKey: ["/catalog/products", "open", openSku], enabled: Boolean(openSku) && !selected,
    queryFn: async () => (await api.get<Page<ProductRow>>(`/catalog/products${qs({ q: openSku, limit: 5 })}`)).items.find((p) => p.sku === openSku) ?? null,
  });
  const current = selected ?? deepLinked.data ?? null;
  const clear = () => { setSelected(null); setParams({}, { replace: true }); };
  return (
    <>
      <PageHeader title="Catalog" description="Products and prices. Quotes always take the price from here; existing quotes and orders keep the price they were made with."
        actions={manage && <>
          <Button variant="secondary" icon={Upload} onClick={() => setImporting(true)}>Import</Button>
          <Button icon={Plus} onClick={() => setParams({ new: "1" })}>Add product</Button>
        </>} />
      <DataTable<ProductRow> label="Products" path="/catalog/products" params={{ active: active || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search SKU or name" onRowClick={manage ? setSelected : undefined}
        filters={<FilterSelect label="Show" value={active} onChange={setActive} options={[["true", "Active products"], ["false", "Inactive products"], ["", "All products"]]} />}
        emptyTitle="Your catalog is empty" empty="Add products one by one, or import your price list from a spreadsheet."
        emptyAction={manage ? <div className="row"><Button icon={Plus} onClick={() => setParams({ new: "1" })}>Add product</Button><Button variant="secondary" icon={Upload} onClick={() => setImporting(true)}>Import a spreadsheet</Button></div> : undefined}
        columns={[
          { header: "Product", primary: true, cell: (r) => <div><div>{r.name}</div><div className="cell-sub mono">{r.sku}</div></div> },
          { header: "Unit price", align: "right", cell: (r) => <Money value={r.unit_price} /> },
          { header: "Type", cell: (r) => (r.is_physical ? "Physical" : "Service / licence") },
          { header: "Status", cell: (r) => <StatusPill value={r.is_active ? "active" : "inactive"} /> },
          { header: "Updated", cell: (r) => <When at={r.updated_at} /> },
        ]} />
      {(adding || current) && manage && <ProductDrawer key={current?.sku ?? "new"} product={adding ? null : current} onClose={clear} />}
      <ImportDialog open={importing} onClose={() => setImporting(false)} kind="products" title="Import products"
        template={TEMPLATE} templateName="flowops-products-template.csv" invalidate={["/catalog/products"]}
        help="One row per product: sku, name, unit_price (before GST) and, optionally, is_physical (yes/no). New SKUs only; edit existing products here." />
      {!manage && <p className="small muted" style={{ marginTop: 12 }}><Package size={13} style={{ verticalAlign: -2 }} /> Only sales managers and administrators can change the catalog.</p>}
    </>
  );
}
