import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import type { Api, Order, Outcome, Payment } from "../api";
import { ApiError, date, euros, label } from "../api";
import { ErrorNotice, Loading, Page, Panel, Status } from "../ui";

export function OrdersPage({ api }: { api: Api }) {
  const orders = useQuery({ queryKey: ["orders"], queryFn: () => api<Order[]>("/orders"), refetchInterval: 2000 });
  return <Page title="Orders" description="Track payments and delivery of your purchases.">
    {orders.isPending && <Loading/>}<ErrorNotice error={orders.error} retry={() => void orders.refetch()}/>
    {orders.data?.length === 0 && <Panel>No orders yet. <Link to="/">Browse products</Link>.</Panel>}
    <div className="stack">{orders.data?.map(order => <Panel key={order.order_id}>
      <div className="split"><Link to={`/orders/${order.order_id}`}>Order {order.order_id.slice(0, 8)}</Link><Status value={order.status}/></div>
      <div className="split"><span className="muted">{date(order.placed_at)}</span><strong>{euros(order.payable_cents)}</strong></div>
      <p>{order.delivered_units} of {order.lines.reduce((n, l) => n + l.quantity, 0)} cards delivered</p>
    </Panel>)}</div>
  </Page>;
}

export function OrderPage({ api }: { api: Api }) {
  const { orderId = "" } = useParams();
  const cache = useQueryClient();
  const order = useQuery({ queryKey: ["order", orderId], queryFn: () => api<Order>(`/orders/${orderId}`), refetchInterval: 1200 });
  const paymentId = order.data?.payment_id;
  const payment = useQuery({ queryKey: ["payment", paymentId], enabled: !!paymentId,
    queryFn: async () => {
      try { return await api<Payment>(`/payments/${paymentId}`); }
      catch (e) { if (e instanceof ApiError && e.status === 404) return null; throw e; }
    }, refetchInterval: 1200 });
  function refresh() {
    for (const key of [["order", orderId], ["payment", paymentId], ["orders"], ["loyalty"], ["history"], ["cards"]]) {
      void cache.invalidateQueries({ queryKey: key });
    }
  }
  const pay = useMutation({ mutationFn: (outcome: Outcome) => api<Payment>(`/orders/${orderId}/payment`, "POST", { outcome }), onSuccess: result => { cache.setQueryData(["payment", result.payment_id], result); }, onSettled: refresh });
  const cancel = useMutation({ mutationFn: () => api<Order>(`/orders/${orderId}/cancel`, "POST"), onSuccess: result => { cache.setQueryData(["order", orderId], result); }, onSettled: refresh });
  const data = order.data;
  const busy = pay.isPending || cancel.isPending;
  return <Page title="Order details" description={orderId}>
    <Link to="/orders">← All orders</Link>
    {order.isPending && <Loading/>}<ErrorNotice error={order.error} retry={() => void order.refetch()}/>
    {data && <div className="two-column">
      <Panel className="stack"><div className="split"><h2>Purchase</h2><Status value={data.status}/></div>
        <p className="muted">Placed {date(data.placed_at)}</p>
        {data.lines.map(line => <div className="line" key={line.order_item_id}>
          <div className="split"><strong>{euros(line.denomination_cents)} gift card × {line.quantity}</strong><span>{euros(line.unit_price_cents * line.quantity)}</span></div>
          <p>Recipient: {line.recipient}</p>
        </div>)}
        <div className="split"><span>Subtotal</span><span>{euros(data.subtotal_cents)}</span></div>
        <div className="split"><span>Discount</span><span>{euros(data.discount_cents)}</span></div>
        <div className="split total"><span>Payable</span><strong>{euros(data.payable_cents)}</strong></div>
        <p>{data.delivered_units} / {data.lines.reduce((n, l) => n + l.quantity, 0)} cards delivered</p>
        {data.cancellation_reason && <p className="notice">Cancellation: {label(data.cancellation_reason)}</p>}
        {data.fulfillment_error && <p className="notice error" role="alert">Fulfillment: {data.fulfillment_error}</p>}
        {data.status === "fulfilled" && <Link className="button" to="/cards">View your gift cards</Link>}
      </Panel>
      <Panel className="summary stack"><h2>Simulated payment</h2>
        <p className="muted">No real money is charged. Choose a provider outcome for the demonstration.</p>
        <div className="split"><span>Payment status</span><Status value={payment.data?.status ?? "pending"}/></div>
        {data.status === "pending_payment" && <p>Payment deadline: {date(data.expires_at)}</p>}
        {data.status === "pending_payment" && (!payment.data || payment.data.status === "pending") && <div className="stack">
          <button disabled={busy} onClick={() => pay.mutate("success")}>Simulate success</button>
          <button className="secondary" disabled={busy} onClick={() => pay.mutate("failure")}>Simulate failure</button>
          <button className="secondary" disabled={busy} onClick={() => pay.mutate("unknown")}>Simulate timeout</button>
          <p className="muted">A timeout can be retried on the same payment.</p>
        </div>}
        {data.status === "pending_payment" && <button className="danger" disabled={busy} onClick={() => cancel.mutate()}>Cancel order</button>}
        <ErrorNotice error={payment.error || pay.error || cancel.error}/>
        <button className="secondary" disabled={busy} onClick={refresh}>Refresh status</button>
        <p className="muted" role="status">Status updates automatically while this page is open.</p>
      </Panel>
    </div>}
  </Page>;
}
