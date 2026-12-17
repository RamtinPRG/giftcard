// @vitest-environment jsdom

import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Cart, Order, Payment, Product } from "./api";
import { maxRedeem } from "./api";
import { checkoutKey } from "./pages/Cart";

const product: Product = { product_id: "product-1", name: "Demo card", price_cents: 5000, denomination_cents: 5000, active: true, version: 1, currency: "EUR" };
const line = { order_item_id: "item-1", product_id: product.product_id, version: 1, quantity: 2, recipient: "recipient@example.com", unit_price_cents: 5000, denomination_cents: 5000 };
const empty: Cart = { revision: 0, lines: [], subtotal_cents: 0, currency: "EUR" };
const full: Cart = { ...empty, revision: 1, lines: [line], subtotal_cents: 10000 };
const placed: Order = { order_id: "order-1", payment_id: "payment-1", cart_revision: 1, status: "pending_payment", lines: [line], subtotal_cents: 10000, discount_cents: 100, payable_cents: 9900, reserved_points: 100, currency: "EUR", placed_at: "2026-12-17T00:00:00Z", expires_at: "2026-12-17T00:15:00Z", cancellation_reason: null, delivered_units: 0, fulfillment_error: null };
const paid: Payment = { payment_id: "payment-1", order_id: "order-1", amount_cents: 9900, currency: "EUR", status: "succeeded" };
const loyalty = { balance: 500, available_points: 500, reserved_points: 0 };
const customer = { user_id: "customer-1", role: "customer" };
const admin = { user_id: "admin-1", role: "admin" };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function mockBackend(handler: (path: string, method: string, body: unknown) => Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^\/api/, "");
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    return handler(path, init?.method ?? "GET", body);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
function session(path: string) {
  sessionStorage.setItem("giftcard.session", "demo-token");
  window.history.replaceState({}, "", path);
}
beforeEach(() => { sessionStorage.clear(); window.history.replaceState({}, "", "/"); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); });

describe("GiftCard frontend", () => {
  it("renders the public catalog without customer controls", async () => {
    mockBackend(path => path === "/products" ? json([product]) : json({}, 404));
    render(<App/>);
    expect(screen.getByRole("heading", { name: "GiftCard" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Demo card" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in to purchase" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add to cart" })).not.toBeInTheDocument();
  });

  it("signs in, sends the bearer token and signs out", async () => {
    window.history.replaceState({}, "", "/login");
    const fetchMock = mockBackend((path, method, body) => {
      if (path === "/auth/login" && method === "POST") {
        expect(body).toEqual({ email: "buyer@example.com", password: "demo-password-123" });
        return json({ access_token: "demo-token", token_type: "bearer", expires_in: 3600 });
      }
      if (path === "/auth/me") return json(customer);
      if (path === "/auth/logout" && method === "POST") return new Response(null, { status: 204 });
      if (path === "/products") return json([]);
      return json({}, 404);
    });
    render(<App/>);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "buyer@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "demo-password-123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("link", { name: "Cart" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/me", expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer demo-token" }) }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(sessionStorage.getItem("giftcard.session")).toBeNull());
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("redirects an expired session away from a protected page", async () => {
    session("/cart");
    mockBackend(path => path === "/auth/me" ? json({ detail: "Invalid credentials" }, 401) : json({}, 404));
    render(<App/>);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(sessionStorage.getItem("giftcard.session")).toBeNull();
  });

  it("submits a cart using the accepted Catalog version", async () => {
    session("/");
    const handler = vi.fn((path: string, method: string, body: unknown) => {
      if (path === "/auth/me") return json(customer);
      if (path === "/products") return json([product]);
      if (path === "/cart" && method === "GET") return json(empty);
      if (path === "/cart" && method === "PUT") {
        expect(body).toEqual({ expected_revision: 0, lines: [{ product_id: "product-1", version: 1, quantity: 2, recipient: "recipient@example.com" }] });
        return json(full);
      }
      return json({}, 404);
    });
    mockBackend(handler); render(<App/>);
    fireEvent.change(await screen.findByLabelText("Recipient email"), { target: { value: line.recipient } });
    fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(await screen.findByRole("link", { name: "View cart" })).toBeInTheDocument();
    expect(handler).toHaveBeenCalledWith("/cart", "PUT", expect.any(Object));
  });

  it("requires explicit acceptance and saving of changed offers", async () => {
    session("/cart");
    let cart = full;
    const current = { ...product, price_cents: 4000, version: 2 };
    mockBackend((path, method, body) => {
      if (path === "/auth/me") return json(customer);
      if (path === "/products") return json([current]);
      if (path === "/loyalty") return json(loyalty);
      if (path === "/cart" && method === "GET") return json(cart);
      if (path === "/cart" && method === "PUT") {
        expect(body).toEqual({ expected_revision: 1, lines: [{ product_id: "product-1", version: 2, quantity: 2, recipient: line.recipient }] });
        cart = { ...full, revision: 2, subtotal_cents: 8000, lines: [{ ...line, version: 2, unit_price_cents: 4000 }] };
        return json(cart);
      }
      return json({}, 404);
    });
    render(<App/>);
    const accept = await screen.findByRole("button", { name: "Accept current offers" });
    expect(screen.getByRole("button", { name: "Place order" })).toBeDisabled();
    fireEvent.click(accept);
    expect(screen.getByRole("button", { name: "Place order" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Save cart" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Place order" })).toBeEnabled());
  });

  it("retries checkout with the same key, then simulates payment", async () => {
    session("/cart");
    let checkoutCalls = 0;
    let key: string | undefined;
    let paymentDone = false;
    mockBackend((path, method, body) => {
      if (path === "/auth/me") return json(customer);
      if (path === "/products") return json([product]);
      if (path === "/cart") return json(full);
      if (path === "/loyalty") return json(loyalty);
      if (path === "/orders/checkout" && method === "POST") {
        checkoutCalls++;
        const data = body as { expected_revision: number; points: number; idempotency_key: string };
        expect(data.expected_revision).toBe(1); expect(data.points).toBe(100);
        if (checkoutCalls === 1) { key = data.idempotency_key; return json({ detail: "Temporary failure" }, 503); }
        expect(data.idempotency_key).toBe(key);
        return json(placed, 201);
      }
      if (path === "/orders/order-1" && method === "GET") return json(paymentDone ? { ...placed, status: "fulfilled", delivered_units: 2 } : placed);
      if (path === "/payments/payment-1") return paymentDone ? json(paid) : json({}, 404);
      if (path === "/orders/order-1/payment" && method === "POST") {
        expect(body).toEqual({ outcome: "success" }); paymentDone = true; return json(paid);
      }
      return json({}, 404);
    });
    render(<App/>);
    fireEvent.change(await screen.findByLabelText("Points to redeem"), { target: { value: "100" } });
    fireEvent.click(screen.getByRole("button", { name: "Place order" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Temporary failure");
    fireEvent.click(screen.getByRole("button", { name: "Place order" }));
    fireEvent.click(await screen.findByRole("button", { name: "Simulate success" }));
    expect(await screen.findByRole("link", { name: "View your gift cards" })).toBeInTheDocument();
    expect(checkoutCalls).toBe(2);
  });

  it("keeps the original admin version in a conflicting update", async () => {
    session("/admin");
    mockBackend((path, method, body) => {
      if (path === "/auth/me") return json(admin);
      if (path === "/admin/products" && method === "GET") return json([product]);
      if (path === "/admin/products/product-1" && method === "PUT") {
        expect(body).toEqual({ name: product.name, price_cents: 4500, denomination_cents: 5000, active: true, expected_version: 1 });
        return json({ detail: "Product version changed; reload and retry" }, 409);
      }
      return json({}, 404);
    });
    render(<App/>);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Demo card" }));
    fireEvent.change(screen.getByLabelText("Selling price (cents)"), { target: { value: "4500" } });
    fireEvent.click(screen.getByRole("button", { name: "Save product" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Product version changed");
  });

  it("keeps checkout keys scoped to the customer, revision and points", () => {
    const key = checkoutKey("alice", 1, 100);
    expect(checkoutKey("alice", 1, 100)).toBe(key);
    expect(checkoutKey("bob", 1, 100)).not.toBe(key);
    expect(checkoutKey("alice", 2, 100)).not.toBe(key);
    expect(checkoutKey("alice", 1, 200)).not.toBe(key);
    expect(maxRedeem(1499, 500)).toBe(200);
    expect(maxRedeem(1499, 150)).toBe(100);
  });
});
