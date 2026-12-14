import { NavLink, Outlet } from "react-router-dom";
import { useDatasets } from "../state/DatasetContext";
import { fmtInt } from "../lib/format";
import { SourceBadge, cx } from "./ui";

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/data", label: "Auction Data" },
  { to: "/inventory", label: "Inventory Intelligence" },
  { to: "/simulator", label: "Floor Simulator" },
  { to: "/models", label: "Model Lab" },
  { to: "/experiments", label: "Experiments" },
  { to: "/integration", label: "API & Integration" },
];

export function Layout() {
  const { datasets, active, setActive, error } = useDatasets();
  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col bg-navy text-white">
        <div className="px-5 pb-4 pt-5">
          <div className="font-brand text-[18px] leading-none" aria-label="KOTAN.ai">
            <span className="font-extrabold text-brand-ink">KOTAN</span>
            <span className="font-normal text-brand-muted">.ai</span>
          </div>
          <div className="mt-0.5 text-[11px] leading-snug text-white/60">Price-Floor Optimization for Publishers &amp; SSPs</div>
        </div>
        <nav className="flex-1 space-y-0.5 px-2" aria-label="Main">
          {NAV.map((n, i) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cx(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
                  isActive ? "bg-white/12 font-medium text-white" : "text-white/70 hover:bg-white/6 hover:text-white",
                )
              }
            >
              <span className="w-4 text-right text-[11px] tabular-nums text-white/40">{i + 1}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-white/10 px-4 py-3 text-[11px] text-white/50">
          Demo environment · not for production use
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-4 border-b border-line bg-surface px-6 py-2.5">
          <div className="flex min-w-0 items-center gap-3">
            <label htmlFor="dataset-select" className="text-xs font-medium text-ink2">
              Active dataset
            </label>
            <select
              id="dataset-select"
              className="max-w-sm rounded-md border border-line bg-white px-2 py-1 text-sm"
              value={active?.dataset_id ?? ""}
              onChange={(e) => setActive(e.target.value || null)}
              disabled={!datasets.length}
            >
              {!datasets.length && <option value="">No datasets loaded</option>}
              {datasets.map((d) => (
                <option key={d.dataset_id} value={d.dataset_id}>
                  {d.name}
                </option>
              ))}
            </select>
            {active && (
              <>
                <SourceBadge source={{ kind: active.source_kind, label: "", detail: active.source_kind === "synthetic" ? "Demo data — generated for illustration, not customer observations." : `Uploaded from ${active.source_filename}` }} />
                <span className="hidden text-xs text-muted lg:inline">
                  {fmtInt(active.row_count)} auctions · {active.currency} · {active.auction_type.replace("_", "-")}
                </span>
              </>
            )}
          </div>
          {error && <span className="text-xs text-bad-ink">API unreachable</span>}
        </header>
        {active?.source_kind === "synthetic" && (
          <div className="border-b border-warn-line bg-warn-bg px-6 py-1.5 text-xs text-warn-ink">
            ◆ Demo data — generated for illustration, not customer observations.
          </div>
        )}
        <main className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
          <div className="mx-auto max-w-[1400px]">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
