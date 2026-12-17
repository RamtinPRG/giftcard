import { useState } from "react";
import type { FormEvent } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { Gift } from "lucide-react";
import { Link } from "react-router-dom";
import type { Api, Cart, Principal, Product } from "../api";
import { euros, lineInput } from "../api";
import { ErrorNotice, Loading, Page, Panel } from "../ui";

function ProductCard({ product, api, principal }: { product: Product; api: Api; principal?: Principal }) {
  const [quantity, setQuantity] = useState(1);
  const [recipient, setRecipient] = useState("");
  const cache = useQueryClient();
  const add = useMutation({ mutationFn: async () => {
    const cart = await api<Cart>("/cart");
    const lines = [...cart.lines.map(lineInput), { product_id: product.product_id, version: product.version, quantity, recipient }];
    return api<Cart>("/cart", "PUT", { expected_revision: cart.revision, lines });
  }, onSuccess: cart => { cache.setQueryData(["cart"], cart); } });
  function submit(e: FormEvent<HTMLFormElement>) { e.preventDefault(); add.mutate(); }
  return <Panel className="product">
    <div className="gift-art"><Gift size={36} aria-hidden="true"/><span>{euros(product.denomination_cents)}</span></div>
    <h2>{product.name}</h2><p className="price">{euros(product.price_cents)}</p><p className="muted">Face value {euros(product.denomination_cents)} · v{product.version}</p>
    {principal?.role === "customer" ? <form className="stack" onSubmit={submit}>
      <label>Recipient email<input type="email" required maxLength={320} value={recipient} onChange={e => setRecipient(e.target.value)}/></label>
      <label>Quantity<input type="number" min={1} max={100} step={1} required value={Number.isFinite(quantity) ? quantity : ""} onChange={e => setQuantity(e.target.valueAsNumber)}/></label>
      <button disabled={add.isPending}>Add to cart</button>
      <ErrorNotice error={add.error}/>
      {add.isError && <Link to="/cart">Review cart and accepted prices</Link>}
      {add.isSuccess && <p role="status">Added. <Link to="/cart">View cart</Link></p>}
    </form> : !principal ? <Link className="button" to="/login">Sign in to purchase</Link> : null}
  </Panel>;
}

export function CatalogPage({ api, principal }: { api: Api; principal?: Principal }) {
  const products = useQuery({ queryKey: ["products"], queryFn: () => api<Product[]>("/products") });
  return <Page title="GiftCard" description="Digital gift cards for every occasion. Choose a value, a recipient, and a simulated payment.">
    {products.isPending && <Loading/>}<ErrorNotice error={products.error} retry={() => void products.refetch()}/>
    {products.data?.length === 0 && <Panel><p>No active products yet.</p>{principal?.role === "admin" && <Link to="/admin">Create a product</Link>}</Panel>}
    <div className="tiles">{products.data?.map(product => <ProductCard key={`${product.product_id}:${product.version}`} product={product} api={api} principal={principal}/>)}</div>
  </Page>;
}
