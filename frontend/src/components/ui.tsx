import { useId, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Capability, DataSource } from "../api/types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-ink2">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, subtitle, actions, children, className }: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cx("rounded-lg border border-line bg-surface p-4 shadow-xs", className)}>
      {(title || actions) && (
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-sm font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-ink2">{subtitle}</p>}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function InfoTip({ text, label = "?" }: { text: ReactNode; label?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span className="relative inline-flex align-middle">
      <button
        type="button"
        aria-describedby={open ? id : undefined}
        aria-label="Definition"
        className="ml-1 inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[10px] leading-none text-muted hover:border-ink2 hover:text-ink2 focus:outline-none focus-visible:ring-2 focus-visible:ring-navy/40"
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
      >
        {label}
      </button>
      {open && (
        <span
          role="tooltip"
          id={id}
          className="absolute left-1/2 top-5 z-30 w-64 -translate-x-1/2 rounded-md bg-navy px-3 py-2 text-xs font-normal leading-snug text-white shadow-lg"
        >
          {text}
        </span>
      )}
    </span>
  );
}

export function Metric({ label, value, sub, tip, tone }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tip?: ReactNode;
  tone?: "default" | "muted";
}) {
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex items-center text-xs font-medium text-ink2">
        {label}
        {tip && <InfoTip text={tip} />}
      </div>
      <div className={cx("mt-1 text-2xl font-semibold tracking-tight", tone === "muted" ? "text-muted" : "text-ink")}>
        {value}
      </div>
      {sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}
    </div>
  );
}

type Tone = "neutral" | "navy" | "good" | "warn" | "bad" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-plane text-ink2 border-line",
  navy: "bg-navy text-white border-navy",
  good: "bg-good-bg text-good-ink border-good-line",
  warn: "bg-warn-bg text-warn-ink border-warn-line",
  bad: "bg-bad-bg text-bad-ink border-bad-line",
  info: "bg-info-bg text-info-ink border-info-line",
};

export function Badge({ children, tone = "neutral", title }: { children: ReactNode; tone?: Tone; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium", TONES[tone])}>
      {children}
    </span>
  );
}

/** Says where the numbers on screen come from. Never omitted on a results view. */
export function SourceBadge({ source, kind }: {
  source?: DataSource | null;
  kind?: "simulation" | "model_prediction" | "simulated_experiment" | "observed_experiment";
}) {
  const parts: ReactNode[] = [];
  if (source) {
    parts.push(
      <Badge key="src" tone={source.kind === "synthetic" ? "warn" : "info"} title={source.detail}>
        {source.kind === "synthetic" ? "◆ Demo data" : "● Uploaded historical data"}
      </Badge>,
    );
  }
  if (kind === "simulation") parts.push(<Badge key="k" tone="navy" title="Offline replay of historical bids — not realised revenue">Simulated scenario</Badge>);
  if (kind === "model_prediction") parts.push(<Badge key="k" tone="navy" title="Predicted by a trained model — not realised revenue">Model prediction</Badge>);
  if (kind === "simulated_experiment") parts.push(<Badge key="k" tone="navy" title="Arms replayed from historical bids">Simulated experiment</Badge>);
  if (kind === "observed_experiment") parts.push(<Badge key="k" tone="neutral">Observed records</Badge>);
  return <span className="inline-flex flex-wrap items-center gap-1.5">{parts}</span>;
}

export function LevelBadge({ level }: { level: Capability["level"] }) {
  if (level === "full") return <Badge tone="good">✓ Supported</Badge>;
  if (level === "partial") return <Badge tone="warn">◐ Partial</Badge>;
  return <Badge tone="bad">✕ Not supported</Badge>;
}

export function Button({ variant = "primary", className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
}) {
  const styles = {
    primary: "bg-navy text-white hover:bg-navy-2 disabled:bg-muted",
    secondary: "border border-line bg-surface text-ink hover:bg-plane disabled:text-muted",
    ghost: "text-ink2 hover:bg-plane hover:text-ink",
    danger: "border border-bad-line bg-surface text-bad-ink hover:bg-bad-bg",
  }[variant];
  return (
    <button
      type="button"
      {...rest}
      className={cx(
        "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed focus:outline-none focus-visible:ring-2 focus-visible:ring-navy/40",
        styles,
        className,
      )}
    />
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 py-6 text-sm text-ink2">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-navy" />
      {label}
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start justify-between gap-3 rounded-md border border-bad-line bg-bad-bg px-3 py-2 text-sm text-bad-ink">
      <span>
        <strong className="font-semibold">✕ Error.</strong> {message}
      </span>
      {onRetry && (
        <button className="shrink-0 underline" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Notice({ tone = "info", title, children }: { tone?: "info" | "warn" | "good" | "bad"; title?: string; children: ReactNode }) {
  const style = {
    info: "border-info-line bg-info-bg text-info-ink",
    warn: "border-warn-line bg-warn-bg text-warn-ink",
    good: "border-good-line bg-good-bg text-good-ink",
    bad: "border-bad-line bg-bad-bg text-bad-ink",
  }[tone];
  const icon = { info: "ⓘ", warn: "▲", good: "✓", bad: "✕" }[tone];
  return (
    <div className={cx("rounded-md border px-3 py-2 text-sm", style)}>
      {title && (
        <div className="font-semibold">
          {icon} {title}
        </div>
      )}
      <div className={title ? "mt-0.5" : ""}>{!title && <span className="mr-1">{icon}</span>}{children}</div>
    </div>
  );
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-lg border border-dashed border-line bg-surface px-6 py-12 text-center">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {children && <div className="mt-1 max-w-md text-sm text-ink2">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Field({ label, tip, children, hint }: { label: string; tip?: ReactNode; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="flex items-center text-xs font-medium text-ink2">
        {label}
        {tip && <InfoTip text={tip} />}
      </span>
      <span className="mt-1 block">{children}</span>
      {hint && <span className="mt-0.5 block text-[11px] text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "w-full rounded-md border border-line bg-white px-2 py-1.5 text-sm text-ink focus:border-navy focus:outline-none focus:ring-2 focus:ring-navy/20 disabled:bg-plane";

export function Th({ children, right, tip }: { children?: ReactNode; right?: boolean; tip?: ReactNode }) {
  return (
    <th className={cx("whitespace-nowrap border-b border-line px-2 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted", right ? "text-right" : "text-left")}>
      {children}
      {tip && <InfoTip text={tip} />}
    </th>
  );
}

export function Td({ children, right, className }: { children?: ReactNode; right?: boolean; className?: string }) {
  return <td className={cx("border-b border-line/70 px-2 py-1.5 text-sm", right && "whitespace-nowrap text-right tabular-nums", className)}>{children}</td>;
}
