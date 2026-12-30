"use client";

import { BookOpen, LogOut, ShieldCheck, Sparkles, X } from "lucide-react";
import { createContext, type FormEvent, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { ReadingRoom } from "./reading-room";
import "./workspace-access.css";

type User = { username: string; role: "owner" | "reader"; expires: number };
type Status = { enabled: boolean; user: User | null };
const channelName = "novelos-account";

async function account(action: "status" | "login" | "logout", body?: object): Promise<Status> {
  const response = await fetch("/api/auth/" + action, {
    method: action === "status" ? "GET" : "POST",
    credentials: "same-origin", cache: "no-store", redirect: "error",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 429) {
    throw new Error(`请求过于频繁，请在 ${response.headers.get("Retry-After") || "60"} 秒后重试。`);
  }
  if (action === "logout" && response.status === 401) return { enabled: true, user: null };
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result?.detail === "string" ? result.detail : "账号服务暂不可用。");
  if (typeof result?.enabled !== "boolean" || (result.user !== null && (
    !result.enabled || typeof result.user?.username !== "string" || !Number.isInteger(result.user?.expires)
    || !["owner", "reader"].includes(result.user?.role)
  ))) throw new Error("登录状态无效，请重试。");
  return result;
}

function message(error: unknown) {
  return error instanceof Error && !(error instanceof TypeError) && !(error instanceof SyntaxError)
    ? error.message : "无法连接本机账号服务，请稍后重试。";
}

function AccountPanel({ children }: { children: ReactNode }) {
  return (
    <main className="account-stage">
      <section className="account-card">
        <div className="account-brand"><span className="brand-mark"><Sparkles size={17} /></span>NovelOS</div>
        {children}
      </section>
    </main>
  );
}

export function LoginPanel({ onLogin }: { onLogin: (username: string, password: string) => Promise<void> }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setPending(true);
    setError("");
    try {
      await onLogin(String(data.get("username")).trim(), String(data.get("password")));
    } catch (error) {
      const password = form.elements.namedItem("password") as HTMLInputElement;
      password.value = "";
      password.focus();
      setError(message(error));
    } finally {
      setPending(false);
    }
  }
  return (
    <AccountPanel>
      <h1>登录本机工作区</h1>
      <form onSubmit={submit} method="post">
        <label>账号<input name="username" autoComplete="username" maxLength={48} required /></label>
        <label>密码<input name="password" type="password" autoComplete="current-password" maxLength={256} required /></label>
        {error && <p role="alert">{error}</p>}
        <GlassButton type="submit" material="tinted" className="glass-primary" disabled={pending}>
          {pending ? "正在登录…" : "登录"}
        </GlassButton>
      </form>
      <p>请使用本机管理员创建的账号。忘记密码时，可请管理员在终端重设。</p>
    </AccountPanel>
  );
}

function AccountButton({ user, onLogout }: { user: User | null; onLogout: () => Promise<void> }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const label = user ? "退出登录" : "启用登录保护";
  async function signOut() {
    setBusy(true);
    try { await onLogout(); }
    catch (error) { setError(message(error)); }
    finally { setBusy(false); }
  }
  return (
    <>
      <button type="button" className="icon-button" aria-label={label} title={user ? user.username + " · 退出登录" : label}
        onClick={() => { setError(""); dialog.current?.showModal(); }}>
        {user ? <LogOut size={16} /> : <ShieldCheck size={16} />}
      </button>
      <dialog className="account-card account-dialog" ref={dialog} aria-labelledby="account-title">
        <button className="icon-button account-close" aria-label="关闭" onClick={() => dialog.current?.close()}><X size={16} /></button>
        <h2 id="account-title">{label}</h2>
        {user ? (
          <>
            <p>当前账号为 <strong>{user.username}</strong>。{user.role === "owner" && "退出前请保存未提交的修改。"}同一浏览器中的其他工作区标签页也会退出。</p>
            {error && <p role="alert">{error}</p>}
            <GlassButton material="tinted" className="glass-primary" disabled={busy} onClick={signOut}>
              {busy ? "正在退出…" : "确认退出"}
            </GlassButton>
          </>
        ) : (
          <>
            <p>当前工作区无需登录。请先保存修改，在项目根目录的本机终端执行下方命令，将「账号名」换成你选择的名称。</p>
            <code>python -m backend.app.core.auth init 账号名</code>
            <p>使用项目虚拟环境和服务所用的数据库路径。按提示输入两次密码，首个账号将成为现有作品的唯一所有者。</p>
            <GlassButton material="tinted" className="glass-primary" onClick={() => window.location.reload()}>已初始化，刷新工作区</GlassButton>
          </>
        )}
      </dialog>
    </>
  );
}

const AccountControl = createContext<ReactNode>(null);

export function WorkspaceAccountButton() {
  return useContext(AccountControl);
}

export function WorkspaceAccess({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const channel = useRef<BroadcastChannel | null>(null);
  const check = useCallback(async () => {
    const current = ++generation.current;
    try {
      const next = await account("status");
      if (current !== generation.current) return;
      setStatus(next);
      setError("");
    } catch (error) {
      if (current === generation.current) setError(message(error));
    }
  }, []);

  useEffect(() => {
    const refresh = () => { if (!document.hidden) void check(); };
    if (typeof BroadcastChannel !== "undefined") {
      channel.current = new BroadcastChannel(channelName);
      channel.current.onmessage = () => {
        ++generation.current;
        setStatus({ enabled: true, user: null });
        void check();
      };
    }
    void check();
    const timer = window.setInterval(refresh, 30_000);
    window.addEventListener("pageshow", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      channel.current?.close();
      window.clearInterval(timer);
      window.removeEventListener("pageshow", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [check]);

  const expires = status?.user?.expires;
  useEffect(() => {
    if (!expires) return;
    const timer = window.setTimeout(() => {
      ++generation.current;
      setStatus({ enabled: true, user: null });
    }, Math.max(0, expires * 1000 - Date.now()));
    return () => window.clearTimeout(timer);
  }, [expires]);

  async function signIn(username: string, password: string) {
    await account("login", { username, password });
    const verified = await account("status");
    if (!verified.user) throw new Error("无法保持登录，请允许本站使用 Cookie 后重试。");
    ++generation.current;
    setStatus(verified);
    setError("");
  }
  async function signOut() {
    await account("logout");
    ++generation.current;
    setStatus({ enabled: true, user: null });
    channel.current?.postMessage("logout");
  }

  if (!status) return (
    <AccountPanel>
      {error ? <>
        <p role="alert">{error}</p>
        <GlassButton onClick={check}>重新连接</GlassButton>
      </> : <p role="status">正在连接本机工作区…</p>}
    </AccountPanel>
  );
  if (status.enabled && !status.user) return <LoginPanel onLogin={signIn} />;
  const control = <AccountButton user={status.user} onLogout={signOut} />;
  if (status.user?.role === "reader") return (
    <ReadingRoom key={status.user.username} onExpired={check}>
      <div className="account-brand"><BookOpen size={18} />只读书架</div>
      <span>{status.user.username}</span>
      {control}
    </ReadingRoom>
  );
  return <AccountControl.Provider value={control}>{children}</AccountControl.Provider>;
}
