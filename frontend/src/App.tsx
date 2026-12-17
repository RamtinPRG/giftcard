import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { Gift, LogOut } from "lucide-react";
import { createApi } from "./api";
import type { Api, Principal, Token } from "./api";
import { ErrorNotice, Loading, Page, Panel } from "./ui";
import { CatalogPage } from "./pages/Catalog";
import { CartPage } from "./pages/Cart";
import { OrdersPage, OrderPage } from "./pages/Orders";
import { CardsPage, LoyaltyPage } from "./pages/Account";
import { AdminPage } from "./pages/Admin";

const SESSION_KEY = "giftcard.session";

function AuthPage({ api, onLogin, register }: { api: Api; onLogin: (token: string) => void; register: boolean }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const navigate = useNavigate();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      if (register) await api<Principal>("/auth/register", "POST", { email, password });
      const result = await api<Token>("/auth/login", "POST", { email, password });
      onLogin(result.access_token);
      navigate("/", { replace: true });
    } catch (e) { setError(e); }
    finally { setBusy(false); }
  }
  return <Page title={register ? "Create an account" : "Sign in"} description="Use a demo account to explore the marketplace.">
    <Panel className="auth-panel"><form onSubmit={submit} className="stack">
      <label>Email<input type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} required /></label>
      <label>Password<input type="password" autoComplete={register ? "new-password" : "current-password"} minLength={register ? 12 : undefined} maxLength={256} value={password} onChange={e => setPassword(e.target.value)} required /></label>
      {register && <p className="muted">Choose at least 12 characters. Do not use a real account password.</p>}
      <ErrorNotice error={error}/>
      <button disabled={busy}>{busy ? "Please wait…" : register ? "Create account" : "Sign in"}</button>
      <Link to={register ? "/login" : "/register"}>{register ? "Already registered? Sign in" : "New here? Register"}</Link>
    </form></Panel>
  </Page>;
}

function Session({ token, onToken }: { token: string | null; onToken: (next: string | null, expected?: string) => void }) {
  const api = createApi(token, () => { if (token) onToken(null, token); });
  const publicApi = createApi(null);
  const me = useQuery({ queryKey: ["principal"], queryFn: () => api<Principal>("/auth/me"), enabled: !!token, retry: false });
  const principal = me.data;
  const [logoutError, setLogoutError] = useState<unknown>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const navigate = useNavigate();
  async function logout() {
    setLoggingOut(true); setLogoutError(null);
    try {
      await api<void>("/auth/logout", "POST");
      onToken(null);
      navigate("/", { replace: true });
    } catch (e) { setLogoutError(e); }
    finally { setLoggingOut(false); }
  }
  function guard(role: Principal["role"], children: ReactNode) {
    if (!principal) return <Navigate to="/login" replace />;
    if (principal.role !== role) return <Page title="Access denied"><p>This page requires a {role} account.</p><Link to="/">Back to catalog</Link></Page>;
    return children;
  }
  return <>
    <header className="site-header"><div className="nav-wrap">
      <Link to="/" className="brand"><Gift size={26} aria-hidden="true"/> GiftCard</Link>
      <nav aria-label="Main navigation">
        <NavLink to="/" end>Catalog</NavLink>
        {principal?.role === "customer" && <><NavLink to="/cart">Cart</NavLink><NavLink to="/orders">Orders</NavLink><NavLink to="/cards">Gift cards</NavLink><NavLink to="/loyalty">Loyalty</NavLink></>}
        {principal?.role === "admin" && <NavLink to="/admin">Admin</NavLink>}
        {!token && <NavLink to="/login">Sign in</NavLink>}
        {token && <button type="button" className="secondary" disabled={loggingOut} onClick={() => void logout()}><LogOut size={15}/> Sign out</button>}
      </nav>
    </div></header>
    <main className="shell">
      <ErrorNotice error={logoutError}/>
      {token && me.isPending ? <Loading/> : token && me.isError ? <ErrorNotice error={me.error} retry={() => void me.refetch()}/> : <Routes>
        <Route path="/" element={<CatalogPage api={api} principal={principal}/>}/>
        <Route path="/login" element={principal ? <Navigate to="/" replace/> : <AuthPage key="login" api={publicApi} register={false} onLogin={onToken}/>}/>
        <Route path="/register" element={principal ? <Navigate to="/" replace/> : <AuthPage key="register" api={publicApi} register onLogin={onToken}/>}/>
        <Route path="/cart" element={guard("customer", <CartPage api={api} customerId={principal?.user_id ?? ""}/>)}/>
        <Route path="/orders" element={guard("customer", <OrdersPage api={api}/>)}/>
        <Route path="/orders/:orderId" element={guard("customer", <OrderPage api={api}/>)}/>
        <Route path="/cards" element={guard("customer", <CardsPage api={api}/>)}/>
        <Route path="/loyalty" element={guard("customer", <LoyaltyPage api={api}/>)}/>
        <Route path="/admin" element={guard("admin", <AdminPage api={api}/>)}/>
        <Route path="*" element={<Page title="Page not found"><Link to="/">Back to catalog</Link></Page>}/>
      </Routes>}
    </main>
    <footer>GiftCard · University project · Simulated payments and gift cards only</footer>
  </>;
}

function SessionCache(props: Parameters<typeof Session>[0]) {
  // Every token gets a fresh cache. Private data cannot leak to the next user.
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } }));
  return <QueryClientProvider client={client}><Session {...props}/></QueryClientProvider>;
}

function Marketplace() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(SESSION_KEY));
  function updateToken(next: string | null, expected?: string) {
    // Ignore late unauthorized responses from an already replaced session.
    if (expected !== undefined && sessionStorage.getItem(SESSION_KEY) !== expected) return;
    if (next) sessionStorage.setItem(SESSION_KEY, next);
    else sessionStorage.removeItem(SESSION_KEY);
    setToken(next);
  }
  return <SessionCache key={token ?? "anonymous"} token={token} onToken={updateToken}/>;
}

export default function App() {
  return <BrowserRouter><Marketplace/></BrowserRouter>;
}
