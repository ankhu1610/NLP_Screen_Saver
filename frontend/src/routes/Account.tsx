import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, messageOf, setCsrf, type Account } from "../lib/api";
import { Button } from "../components/ui/Button";
import { Heading } from "./Library";
import { Dialog } from "../components/Dialog";
export function Access({ onAccount }: { onAccount: (a: Account) => void }) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [register, setRegister] = useState(false),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <section className="panel auth-card">
      <h2>{register ? "Create an account" : "Sign in"}</h2>
      <form
        className="form"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            const a = await api<Account>(
              "/auth/" + (register ? "register" : "login"),
              "POST",
              { email, password },
            );
            setCsrf(a.csrf_token);
            onAccount(a);
          } catch (ex) {
            setErr(messageOf(ex));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Email
          <input
            autoComplete="email"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password
          <input
            autoComplete={register ? "new-password" : "current-password"}
            type="password"
            required
            minLength={10}
            maxLength={256}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {err && (
          <p role="alert" className="error">
            {err}
          </p>
        )}
        <Button variant="primary" type="submit" disabled={busy}>
          {register ? "Register" : "Sign in"}
        </Button>
        <button
          type="button"
          className="text-btn"
          onClick={() => {
            setRegister(!register);
            setErr("");
          }}
        >
          {register ? "Use an existing account" : "Create an account"}
        </button>
      </form>
    </section>
  );
}
export function AccountPage({
  account,
  onAccount,
  logout,
}: {
  account: Account;
  onAccount: (a: Account) => void;
  logout: () => void;
}) {
  const [token, setToken] = useState(""),
    [name, setName] = useState(""),
    [scope, setScope] = useState("read"),
    [err, setErr] = useState(""),
    [confirm, setConfirm] = useState(false);
  const q = useQuery({
    queryKey: ["tokens", account.id],
    queryFn: () =>
      api<{ id: string; name: string; scope: string }[]>("/tokens"),
  });
  async function out(erase = false) {
    try {
      await api(erase ? "/auth/me" : "/auth/logout", erase ? "DELETE" : "POST");
      logout();
    } catch (e) {
      setErr(messageOf(e));
    }
  }
  return (
    <>
      <Heading
        title="Account"
        sub={account.is_demo ? "Private demo workspace" : account.email}
      />
      <div className="health-layout">
        {account.is_demo && <Access onAccount={onAccount} />}
        <section className="panel health-section">
          <h2>Personal access tokens</h2>
          <form
            className="form"
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                const r = await api<{ token: string }>("/tokens", "POST", {
                  name,
                  scope,
                });
                setToken(r.token);
                setName("");
                await q.refetch();
              } catch (ex) {
                setErr(messageOf(ex));
              }
            }}
          >
            <label>
              Token name
              <input
                required
                maxLength={80}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              Access
              <select value={scope} onChange={(e) => setScope(e.target.value)}>
                <option value="read">Read</option>
                <option value="read_write">Read and write</option>
              </select>
            </label>
            <Button type="submit">Create token</Button>
          </form>
          {token && (
            <div className="notice">
              <p>Copy your token now. It is shown once.</p>
              <code>{token}</code>
              <Button onClick={() => setToken("")}>Dismiss</Button>
            </div>
          )}
          {q.data?.map((t) => (
            <div className="token" key={t.id}>
              <span>
                {t.name} · {t.scope}
              </span>
              <Button
                onClick={async () => {
                  await api("/tokens/" + t.id, "DELETE");
                  await q.refetch();
                }}
              >
                Revoke
              </Button>
            </div>
          ))}
        </section>
      </div>
      {err && <p className="error">{err}</p>}
      <div className="account-actions">
        <Button onClick={() => out()}>Sign out</Button>
        <Button onClick={() => setConfirm(true)}>Delete account</Button>
      </div>
      {confirm && (
        <Dialog title="Delete account?" onClose={() => setConfirm(false)}>
          <p>Your saved screens, alerts and conversations will be erased.</p>
          <Button variant="primary" onClick={() => out(true)}>
            Delete my account
          </Button>
        </Dialog>
      )}
    </>
  );
}
