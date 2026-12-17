import { useState } from "react";
import type { FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Api, Product, ProductInput } from "../api";
import { euros } from "../api";
import { ErrorNotice, Loading, Page, Panel } from "../ui";

function ProductForm({ api, product, onDone }: { api: Api; product?: Product; onDone: () => void }) {
  const [name, setName] = useState(product?.name ?? "");
  const [price, setPrice] = useState(product?.price_cents ?? 1000);
  const [denomination, setDenomination] = useState(product?.denomination_cents ?? 1000);
  const [active, setActive] = useState(product?.active ?? true);
  const cache = useQueryClient();
  const save = useMutation({ mutationFn: () => {
    const data: ProductInput = { name, price_cents: price, denomination_cents: denomination, active };
    return product ? api<Product>(`/admin/products/${product.product_id}`, "PUT", { ...data, expected_version: product.version }) : api<Product>("/admin/products", "POST", data);
  }, onSuccess: () => {
    void cache.invalidateQueries({ queryKey: ["admin-products"] });
    void cache.invalidateQueries({ queryKey: ["products"] });
    onDone();
  } });
  function submit(e: FormEvent<HTMLFormElement>) { e.preventDefault(); save.mutate(); }
  return <Panel><form className="stack" onSubmit={submit}>
    <h2>{product ? "Edit product" : "Create product"}</h2>
    {product && <p className="muted">Editing version {product.version}. Concurrent changes are rejected.</p>}
    <fieldset className="stack" disabled={save.isPending}>
      <label>Product name<input required maxLength={120} value={name} onChange={e => setName(e.target.value)}/></label>
      <label>Selling price (cents)<input type="number" min={1} max={1000000000} step={1} required value={Number.isFinite(price) ? price : ""} onChange={e => setPrice(e.target.valueAsNumber)}/></label>
      <label>Denomination (cents)<input type="number" min={1} max={1000000000} step={1} required value={Number.isFinite(denomination) ? denomination : ""} onChange={e => setDenomination(e.target.valueAsNumber)}/></label>
      <label className="checkbox"><input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)}/> Active product</label>
      <button type="submit">{product ? "Save product" : "Create product"}</button>
      <button type="button" className="secondary" onClick={onDone}>Cancel editing</button>
    </fieldset>
    <ErrorNotice error={save.error}/>
    {save.isError && <p className="muted">If the version changed, cancel editing and reload the latest product before retrying.</p>}
  </form></Panel>;
}

export function AdminPage({ api }: { api: Api }) {
  const products = useQuery({ queryKey: ["admin-products"], queryFn: () => api<Product[]>("/admin/products") });
  // Retain the version at the time editing begins; a refetch must not silently overwrite it.
  const [editing, setEditing] = useState<Product | "new" | null>(null);
  return <Page title="Catalog administration" description="Manage prices, denominations and availability. Updates require the version you originally opened.">
    <div className="toolbar"><button onClick={() => setEditing("new")}>New product</button><button className="secondary" onClick={() => void products.refetch()}>Reload products</button></div>
    {products.isPending && <Loading/>}<ErrorNotice error={products.error} retry={() => void products.refetch()}/>
    <div className="two-column">
      <div className="stack">{products.data?.length === 0 && <Panel>No products yet.</Panel>}
        {products.data?.map(p => <Panel key={p.product_id} className="stack"><div className="split"><h2>{p.name}</h2><span className="status">{p.active ? "active" : "inactive"}</span></div><p>{euros(p.price_cents)} selling price · {euros(p.denomination_cents)} face value</p><p className="muted">Version {p.version}</p><button className="secondary" onClick={() => setEditing(p)}>Edit {p.name}</button></Panel>)}
      </div>
      {editing && <ProductForm key={editing === "new" ? "new" : `${editing.product_id}:${editing.version}`} api={api} product={editing === "new" ? undefined : editing} onDone={() => setEditing(null)}/>}
    </div>
  </Page>;
}
