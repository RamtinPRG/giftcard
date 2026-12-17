import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Gift } from "lucide-react";
import type { Api, GiftCard, LedgerEntry, Loyalty } from "../api";
import { date, euros } from "../api";
import { ErrorNotice, Loading, Page, Panel, Status } from "../ui";

export function CardsPage({ api }: { api: Api }) {
  const cards = useQuery({ queryKey: ["cards"], queryFn: () => api<GiftCard[]>("/cards"), refetchInterval: 2000 });
  return <Page title="Your gift cards" description="Issued cards, delivery status and simulated codes for your purchases.">
    {cards.isPending && <Loading/>}<ErrorNotice error={cards.error} retry={() => void cards.refetch()}/>
    {cards.data?.length === 0 && <Panel>No cards yet. <Link to="/orders">Track your orders</Link>.</Panel>}
    <div className="tiles">{cards.data?.map(card => <Panel key={card.gift_card_id} className="stack">
      <div className="gift-art"><Gift size={36} aria-hidden="true"/><span>{euros(card.denomination_cents)}</span></div>
      <div className="split"><strong>Gift card</strong><Status value={card.status}/></div>
      <p>Recipient: {card.recipient}</p><p>Expires: {date(card.expires_at)}</p>
      {card.code && <div className="code-block"><span className="muted">Simulated code</span><code>{card.code}</code></div>}
      <Link to={`/orders/${card.order_id}`}>View order</Link>
    </Panel>)}</div>
  </Page>;
}

export function LoyaltyPage({ api }: { api: Api }) {
  const account = useQuery({ queryKey: ["loyalty"], queryFn: () => api<Loyalty>("/loyalty"), refetchInterval: 2000 });
  const history = useQuery({ queryKey: ["history"], queryFn: () => api<LedgerEntry[]>("/loyalty/history"), refetchInterval: 2000 });
  return <Page title="Loyalty" description="Earn one point per full euro paid. Redeem 100 points for €1 off, up to 20% of a purchase.">
    {(account.isPending || history.isPending) && <Loading/>}<ErrorNotice error={account.error || history.error} retry={() => { void account.refetch(); void history.refetch(); }}/>
    {account.data && <div className="tiles stats">
      {[["Total balance", account.data.balance], ["Reserved points", account.data.reserved_points], ["Available points", account.data.available_points]].map(([name, value]) => <Panel key={name}><p className="muted">{name}</p><p className="price">{value}</p></Panel>)}
    </div>}
    <Panel className="stack"><h2>Order history</h2>
      {history.data?.length === 0 && <p>No points history yet.</p>}
      {history.data?.map(entry => <div key={entry.order_id} className="line">
        <div className="split"><Link to={`/orders/${entry.order_id}`}>Order {entry.order_id.slice(0, 8)}</Link><Status value={entry.status}/></div>
        <p>{entry.points} points requested · {entry.earned_points} earned{entry.payable_cents !== null ? ` · paid ${euros(entry.payable_cents)}` : ""}</p>
      </div>)}
    </Panel>
  </Page>;
}
