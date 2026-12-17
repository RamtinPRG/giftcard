// The public HTTP contracts of the six bounded contexts.
export type Role = "customer" | "admin";
export interface Principal { user_id: string; role: Role }
export interface Token { access_token: string; token_type: string; expires_in: number }
export interface ProductInput {
  name: string; price_cents: number; denomination_cents: number; active: boolean;
}
export interface Product extends ProductInput {
  product_id: string; version: number; currency: "EUR";
}
export interface LineInput {
  product_id: string; version: number; quantity: number; recipient: string;
}
export interface Line extends LineInput {
  order_item_id: string; unit_price_cents: number; denomination_cents: number;
}
export interface Cart { revision: number; lines: Line[]; subtotal_cents: number; currency: "EUR" }
export type OrderStatus = "pending_payment" | "paid" | "cancelled" | "fulfilled";
export interface Order {
  order_id: string; payment_id: string; cart_revision: number; status: OrderStatus;
  lines: Line[]; subtotal_cents: number; discount_cents: number; payable_cents: number;
  reserved_points: number; currency: "EUR"; placed_at: string; expires_at: string;
  cancellation_reason: string | null; delivered_units: number; fulfillment_error: string | null;
}
export type Outcome = "success" | "failure" | "unknown";
export interface Payment {
  payment_id: string; order_id: string; amount_cents: number; currency: "EUR";
  status: "pending" | "succeeded" | "failed" | "refund_pending" | "refunded";
}
export interface GiftCard {
  gift_card_id: string; order_id: string; product_id: string; denomination_cents: number;
  currency: "EUR"; recipient: string; status: "pending_issuance" | "issued" | "delivered" | "expired";
  code: string | null; issued_at: string | null; expires_at: string | null; delivered_at: string | null;
}
export interface Loyalty { balance: number; reserved_points: number; available_points: number }
export interface LedgerEntry {
  order_id: string; points: number; earned_points: number;
  status: "reserved" | "consumed" | "released";
  subtotal_cents: number | null; payable_cents: number | null;
}

function detailMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((entry: unknown) => {
      if (entry && typeof entry === "object" && "msg" in entry) return String(entry.msg);
      return "Invalid input";
    }).join("; ");
  }
  if (detail && typeof detail === "object" && "message" in detail) return String(detail.message);
  return "Request failed";
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, detail: unknown) {
    super(detailMessage(detail));
    this.name = "ApiError";
    this.status = status;
  }
}

export function createApi(token: string | null, onUnauthorized: () => void = () => {}) {
  return async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(`/api${path}`, {
      method, headers, cache: "no-store",
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) {
      if (response.status === 401 && token) onUnauthorized();
      const payload: unknown = await response.json().catch(() => null);
      const detail = payload && typeof payload === "object" && "detail" in payload
        ? payload.detail : `Request failed (${response.status})`;
      throw new ApiError(response.status, detail);
    }
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  };
}
export type Api = ReturnType<typeof createApi>;

export const euros = (cents: number) => new Intl.NumberFormat("en-IE", {
  style: "currency", currency: "EUR",
}).format(cents / 100);
export const date = (value: string | null) => value ? new Date(value).toLocaleString() : "—";
export const label = (value: string) => value.replaceAll("_", " ");
export const lineInput = ({ product_id, version, quantity, recipient }: LineInput): LineInput =>
  ({ product_id, version, quantity, recipient });
export function maxRedeem(subtotalCents: number, availablePoints: number): number {
  return Math.floor(Math.min(Math.floor(subtotalCents / 5), availablePoints) / 100) * 100;
}
