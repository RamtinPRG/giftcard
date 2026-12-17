import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import type { Api, Cart, LineInput, Loyalty, Order, Product } from "../api";
import { euros, lineInput, maxRedeem } from "../api";
import { ErrorNotice, Loading, Page, Panel } from "../ui";

// A retry after a network failure must send the original key, revision and points.
export function checkoutKey(customerId: string, revision: number, points: number): string {
  const storageKey = `giftcard.checkout.${customerId}.${revision}.${points}`;
  const existing = sessionStorage.getItem(storageKey);
  if (existing) return existing;
  const key = crypto.randomUUID();
  sessionStorage.setItem(storageKey, key);
  return key;
}

function CartEditor({ api, customerId, cart, products, loyalty }: {
  api: Api; customerId: string; cart: Cart; products: Product[]; loyalty: Loyalty;
}) {
  const [lines, setLines] = useState<LineInput[]>(() => cart.lines.map(lineInput));
  const [points, setPoints] = useState(0);
  const cache = useQueryClient();
  const navigate = useNavigate();
  const offers = new Map(products.map(p => [p.product_id, p]));
  const dirty = JSON.stringify(lines) !== JSON.stringify(cart.lines.map(lineInput));
  const stale = lines.some(line => offers.get(line.product_id)?.version !== line.version);
  const unavailable = lines.some(line => !offers.has(line.product_id));
  const maximum = maxRedeem(cart.subtotal_cents, loyalty.available_points);
  const validPoints = Number.isInteger(points) && points >= 0 && points % 100 === 0 && points <= maximum;
  const save = useMutation({ mutationFn: () => api<Cart>("/cart", "PUT", { expected_revision: cart.revision, lines }),
    onSuccess: updated => { cache.setQueryData(["cart"], updated); },
    onError: () => { void cache.invalidateQueries({ queryKey: ["products"] }); } });
  const checkout = useMutation({ mutationFn: () => api<Order>("/orders/checkout", "POST", {
    expected_revision: cart.revision, points, idempotency_key: checkoutKey(customerId, cart.revision, points),
  }), onSuccess: order => {
    void cache.invalidateQueries({ queryKey: ["cart"] });
    void cache.invalidateQueries({ queryKey: ["orders"] });
    void cache.invalidateQueries({ queryKey: ["loyalty"] });
    navigate(`/orders/${order.order_id}`);
  }, onError: () => { void cache.invalidateQueries({ queryKey: ["products"] }); } });
  const busy = save.isPending || checkout.isPending;
  function edit(index: number, changes: Partial<LineInput>) {
    setLines(current => current.map((line, i) => i === index ? { ...line, ...changes } : line));
  }
  return <div className="two-column">
    <Panel><h2>Items</h2>
      {cart.lines.length === 0 && lines.length === 0 ? <p>Your cart is empty. <Link to="/">Browse products</Link>.</p> : <form onSubmit={e => { e.preventDefault(); save.mutate(); }} className="stack">
        <fieldset disabled={busy} className="stack">
          {lines.map((line, i) => {
            const product = offers.get(line.product_id);
            const snapshot = cart.lines.find(x => x.product_id === line.product_id && x.version === line.version);
            const unit = snapshot?.unit_price_cents ?? (product?.version === line.version ? product.price_cents : undefined);
            return <div className="line" key={`${i}:${line.product_id}`}>
              <div className="split"><strong>{product?.name ?? `Product ${line.product_id.slice(0, 8)}`}</strong><button className="secondary" type="button" onClick={() => setLines(old => old.filter((_, n) => n !== i))}>Remove item {i + 1}</button></div>
              <p>{unit !== undefined ? `${euros(unit)} per unit` : "Price unavailable"} · Accepted v{line.version}</p>
              {!product ? <p className="notice error">No longer available. Remove this item before checkout.</p> : product.version !== line.version ? <p className="notice">Current offer: {euros(product.price_cents)} · face value {euros(product.denomination_cents)} · v{product.version}</p> : null}
              <div className="fields"><label>Quantity {i + 1}<input type="number" min={1} max={100} step={1} required value={Number.isFinite(line.quantity) ? line.quantity : ""} onChange={e => edit(i, { quantity: e.target.valueAsNumber })}/></label>
                <label>Recipient {i + 1}<input type="email" maxLength={320} required value={line.recipient} onChange={e => edit(i, { recipient: e.target.value })}/></label></div>
            </div>;
          })}
          {stale && !unavailable && <button className="secondary" type="button" onClick={() => setLines(old => old.map(line => ({ ...line, version: offers.get(line.product_id)!.version })))}>Accept current offers</button>}
          <button type="submit" disabled={!dirty || stale || unavailable || busy}>Save cart</button>
          {dirty && <p className="muted">Save your changes before checking out.</p>}
        </fieldset>
      </form>}
      <ErrorNotice error={save.error}/>
      <button type="button" className="secondary" disabled={busy} onClick={() => { void cache.invalidateQueries({ queryKey: ["cart"] }); void cache.invalidateQueries({ queryKey: ["products"] }); void cache.invalidateQueries({ queryKey: ["loyalty"] }); }}>Reload cart and offers</button>
    </Panel>
    <Panel className="summary stack"><h2>Checkout</h2>
      <p className="muted">Saved cart · Revision {cart.revision}</p>
      <div className="split"><span>Subtotal</span><strong>{euros(cart.subtotal_cents)}</strong></div>
      <label>Points to redeem<input type="number" step={100} min={0} max={maximum} value={Number.isFinite(points) ? points : ""} onChange={e => setPoints(e.target.valueAsNumber)} disabled={busy}/></label>
      <p className="muted">{loyalty.available_points} available · maximum {maximum} points for this order. 100 points = €1.</p>
      {!validPoints && <p className="notice error">Enter a valid multiple of 100 within the available limit.</p>}
      <div className="split"><span>Discount</span><span>{validPoints ? euros(points) : "—"}</span></div>
      <div className="split total"><span>Payable</span><strong>{validPoints ? euros(cart.subtotal_cents - points) : "—"}</strong></div>
      <button disabled={busy || dirty || stale || !validPoints || !cart.lines.length} onClick={() => checkout.mutate()}>{checkout.isPending ? "Placing order…" : "Place order"}</button>
      <ErrorNotice error={checkout.error}/>
      {checkout.isError && <p className="muted">Retry with the same cart and points if the request was interrupted. If the order was already created, find it in <Link to="/orders">Orders</Link>. Reload if the cart or reservation changed.</p>}
    </Panel>
  </div>;
}

export function CartPage({ api, customerId }: { api: Api; customerId: string }) {
  const cart = useQuery({ queryKey: ["cart"], queryFn: () => api<Cart>("/cart") });
  const products = useQuery({ queryKey: ["products"], queryFn: () => api<Product[]>("/products") });
  const loyalty = useQuery({ queryKey: ["loyalty"], queryFn: () => api<Loyalty>("/loyalty") });
  return <Page title="Your cart" description="Review the agreed offers, recipients and loyalty discount before placing your order.">
    {(cart.isPending || products.isPending || loyalty.isPending) && <Loading/>}
    <ErrorNotice error={cart.error || products.error || loyalty.error} retry={() => { void cart.refetch(); void products.refetch(); void loyalty.refetch(); }}/>
    {cart.data && products.data && loyalty.data && <CartEditor key={cart.data.revision} api={api} customerId={customerId} cart={cart.data} products={products.data} loyalty={loyalty.data}/>}
  </Page>;
}
