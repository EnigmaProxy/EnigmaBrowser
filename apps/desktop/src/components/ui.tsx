import { AlertTriangle, Check, CheckCircle2, Copy, Info, X, XCircle } from "lucide-react";
import {
  createContext, useCallback, useContext, useEffect, useState, type ButtonHTMLAttributes, type ReactNode,
} from "react";

type Variant = "default" | "primary" | "ghost" | "danger" | "success";

export function Button({ variant = "default", size, icon, loading, children, className = "", ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm"; icon?: ReactNode; loading?: boolean }) {
  const cls = ["btn", variant !== "default" && `btn-${variant}`, size && `btn-${size}`, !children && "btn-icon", className]
    .filter(Boolean).join(" ");
  return (
    <button type="button" className={cls} {...rest} disabled={loading || rest.disabled} aria-busy={loading || undefined}>
      {loading ? <span className="spinner" /> : icon}
      {children}
    </button>
  );
}

export function Badge({ tone, title, children }: { tone?: "success" | "warning" | "danger" | "info" | "accent"; title?: string; children: ReactNode }) {
  return <span className={`badge ${tone ?? ""}`} title={title}>{children}</span>;
}

export function Card({ title, sub, actions, children, className = "", pad }:
  { title?: ReactNode; sub?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`card ${pad ? "card-pad" : ""} ${className}`}>
      {(title || actions) && (
        <div className="card-header">
          <div>
            {title && <div className="card-title">{title}</div>}
            {sub && <div className="card-sub">{sub}</div>}
          </div>
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {children !== undefined && (title || actions ? <div className="card-body">{children}</div> : children)}
    </section>
  );
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1 className="page-title">{title}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {actions && <div className="toolbar">{actions}</div>}
    </header>
  );
}

export function Empty({ icon, title, children, action }: { icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon">{icon}</div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Callout({ tone = "info", children }: { tone?: "info" | "warning" | "danger"; children: ReactNode }) {
  const Icon = tone === "info" ? Info : AlertTriangle;
  return (
    <div className={`callout ${tone === "info" ? "" : tone}`}>
      <Icon size={15} />
      <div>{children}</div>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <Callout tone="danger">
      <div className="row wrap">
        <span style={{ whiteSpace: "pre-wrap" }}>{error}</span>
        {onRetry && <Button size="sm" variant="ghost" onClick={onRetry}>Retry</Button>}
      </div>
    </Callout>
  );
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="stack" style={{ padding: "6px 0" }}>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ height: 18, width: `${90 - i * 12}%` }} />)}
    </div>
  );
}

export function Field({ label, hint, error, children, className = "", aside }:
  { label: string; hint?: ReactNode; error?: string; children: ReactNode; className?: string; aside?: ReactNode }) {
  return (
    <label className={`field ${className}`}>
      <span className="field-label">{label}{aside}</span>
      {children}
      {error ? <span className="field-error">{error}</span> : hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  );
}

export function Toggle({ on, onChange, label, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled}
      className={`toggle ${on ? "on" : ""}`} onClick={() => onChange(!on)} />
  );
}

export function ToggleRow({ title, hint, on, onChange, disabled }:
  { title: string; hint?: ReactNode; on: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <div className="toggle-row">
      <div>
        <div style={{ fontWeight: 550 }}>{title}</div>
        {hint && <div className="field-hint">{hint}</div>}
      </div>
      <Toggle on={on} onChange={onChange} label={title} disabled={disabled} />
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange }:
  { value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="tablist">
      {options.map((o) => (
        <button key={o.value} type="button" role="tab" aria-selected={o.value === value} className={o.value === value ? "on" : ""}
          onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

export function TagInput({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string }) {
  const [draft, setDraft] = useState("");
  const commit = () => {
    const t = draft.trim().replace(/^-+/, "");
    if (t && !value.includes(t)) onChange([...value, t]);
    setDraft("");
  };
  return (
    <div className="tag-input">
      {value.map((t) => (
        <span key={t} className="tag">
          {t}
          <button type="button" aria-label={`remove ${t}`} onClick={() => onChange(value.filter((x) => x !== t))}
            style={{ border: 0, background: "none", cursor: "pointer", padding: "0 0 0 4px", color: "inherit", display: "inline-flex" }}>
            <X size={11} />
          </button>
        </span>
      ))}
      <input value={draft} placeholder={value.length ? "" : placeholder} onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            commit();
          } else if (e.key === "Backspace" && !draft && value.length) {
            onChange(value.slice(0, -1));
          }
        }} />
    </div>
  );
}

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const toast = useToast();
  return (
    <Button size="sm" variant="ghost" className="copy" icon={done ? <Check size={13} /> : <Copy size={13} />}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1400);
        } catch (err) {
          toast.error("Copy failed", (err as Error).message);
        }
      }}>
      {label}
    </Button>
  );
}

export function CodeBlock({ code }: { code: string }) {
  return (
    <div className="code-wrap">
      <pre className="code">{code}</pre>
      <CopyButton text={code} />
    </div>
  );
}

export function Modal({ title, sub, onClose, children, footer, wide }:
  { title: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEscape(onClose);
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true">
        <div className="modal-header">
          <div>
            <div className="modal-title">{title}</div>
            {sub && <div className="card-sub">{sub}</div>}
          </div>
          <Button variant="ghost" size="sm" icon={<X size={15} />} onClick={onClose} aria-label="Close" />
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </>
  );
}

export function Drawer({ title, sub, onClose, children, footer, tabs }:
  { title: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; tabs?: ReactNode }) {
  useEscape(onClose);
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true">
        <div className="modal-header" style={{ paddingBottom: 14 }}>
          <div>
            <div className="modal-title">{title}</div>
            {sub && <div className="card-sub">{sub}</div>}
          </div>
          <Button variant="ghost" size="sm" icon={<X size={15} />} onClick={onClose} aria-label="Close" />
        </div>
        {tabs}
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </aside>
    </>
  );
}

function useEscape(fn: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && fn();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fn]);
}

// ------------------------------------------------------------------ toasts
interface ToastItem { id: number; kind: "success" | "error" | "info"; title: string; message?: string }
interface ToastApi {
  success: (title: string, message?: string) => void;
  error: (title: string, message?: string) => void;
  info: (title: string, message?: string) => void;
}
const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const push = useCallback((kind: ToastItem["kind"], title: string, message?: string) => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs.slice(-3), { id, kind, title, message }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), kind === "error" ? 9000 : 4500);
  }, []);
  const [api] = useState<ToastApi>(() => ({
    success: (t, m) => push("success", t, m),
    error: (t, m) => push("error", t, m),
    info: (t, m) => push("info", t, m),
  }));
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => {
          const Icon = t.kind === "success" ? CheckCircle2 : t.kind === "error" ? XCircle : Info;
          return (
            <div key={t.id} className={`toast ${t.kind}`}>
              <Icon size={16} />
              <div style={{ minWidth: 0 }}>
                <div className="toast-title">{t.title}</div>
                {t.message && <div className="toast-msg">{t.message}</div>}
              </div>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("ToastProvider missing");
  return ctx;
}

// ----------------------------------------------------------------- confirm
interface ConfirmOptions { title: string; message: ReactNode; confirmLabel?: string; danger?: boolean }
const ConfirmContext = createContext<((o: ConfirmOptions) => Promise<boolean>) | null>(null);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<(ConfirmOptions & { resolve: (v: boolean) => void }) | null>(null);
  const confirm = useCallback((o: ConfirmOptions) => new Promise<boolean>((resolve) => setState({ ...o, resolve })), []);
  const close = (v: boolean) => {
    state?.resolve(v);
    setState(null);
  };
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {state && (
        <Modal title={state.title} onClose={() => close(false)} footer={
          <>
            <Button variant="ghost" onClick={() => close(false)}>Cancel</Button>
            <Button variant={state.danger ? "danger" : "primary"} onClick={() => close(true)} autoFocus>
              {state.confirmLabel ?? "Confirm"}
            </Button>
          </>
        }>
          <div className="muted">{state.message}</div>
        </Modal>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const ctx = useContext(ConfirmContext);
  if (!ctx) throw new Error("ConfirmProvider missing");
  return ctx;
}
