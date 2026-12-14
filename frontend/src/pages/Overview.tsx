import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Filters, Overview } from "../api/types";
import { SimpleBars, TrendChart } from "../components/charts";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Metric,
  Notice,
  PageHeader,
  SourceBadge,
  Spinner,
  Td,
  Th,
} from "../components/ui";
import { C } from "../lib/chartTheme";
import { fmtInt, fmtMoney, fmtNum, fmtPct } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

export function useLoadSynthetic() {
  const { refresh, setActive } = useDatasets();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = async (params: Record<string, unknown> = {}) => {
    setBusy(true);
    setError(null);
    try {
      const ds = await api.createSynthetic(params);
      await refresh();
      setActive(ds.dataset_id);
      return ds;
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { load, busy, error };
}

const STEPS = [
  { n: 1, title: "Load auction data", body: "Demo data or your own logs, mapped to a canonical schema.", to: "/data" },
  { n: 2, title: "Diagnose inventory", body: "Fill, price and bid density by segment — with sample sizes.", to: "/inventory" },
  { n: 3, title: "Optimise floors", body: "Evaluate candidate floors against your objective and constraints.", to: "/simulator" },
  { n: 4, title: "Validate with an experiment", body: "Randomised control vs treatment with guardrails and rollback.", to: "/experiments" },
];

export function OverviewPage() {
  const { active, loading: dsLoading, error: dsError } = useDatasets();
  const synth = useLoadSynthetic();
  const navigate = useNavigate();
  const [filters] = useState<Filters>({});
  const ov = useAsync<Overview>(() => (active ? api.overview(active.dataset_id, filters) : null), [active?.dataset_id]);

  const header = (
    <PageHeader
      title="Overview"
      subtitle="Use your own auction data to see how floor prices affect fill rate, CPM and revenue per opportunity — then validate any change with a controlled experiment before it reaches all traffic."
    />
  );

  if (dsLoading) return <>{header}<Spinner /></>;
  if (dsError) return <>{header}<ErrorBanner message={dsError} /></>;
  if (!active) {
    return (
      <>
        {header}
        <Workflow />
        <div className="mt-5">
          <EmptyState
            title="No auction data loaded"
            action={
              <div className="flex gap-2">
                <Button onClick={() => synth.load()} disabled={synth.busy}>
                  {synth.busy ? "Generating 120,000 auctions…" : "Load demo data"}
                </Button>
                <Button variant="secondary" onClick={() => navigate("/data")}>Upload auction data</Button>
              </div>
            }
          >
            Load the reproducible demo dataset to explore every feature, or upload your own auction logs. Demo
            data is clearly labelled everywhere and is never mixed with uploaded data.
          </EmptyState>
          {synth.error && <div className="mt-3"><ErrorBanner message={synth.error} /></div>}
        </div>
      </>
    );
  }

  const o = ov.data;
  const cur = active.currency;
  const caps = Object.fromEntries((o?.capabilities ?? []).map((c) => [c.key, c]));
  const d = o?.definitions ?? {};

  return (
    <>
      {header}
      <Workflow />
      {ov.error && <ErrorBanner message={ov.error} onRetry={ov.reload} />}
      {ov.loading && !o && <Spinner />}
      {o && (
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SourceBadge source={o.data_source} />
            <span className="text-xs text-muted">{o.unit_note}</span>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Metric label="Auction opportunities" value={fmtInt(o.kpis.opportunities)} tip={d.opportunities} />
            <Metric label="Fill rate" value={fmtPct(o.kpis.fill_rate)} tip={d.fill_rate}
              sub={caps.fill_rate?.supported ? undefined : "Not supported by this data"} />
            <Metric label="Avg winning CPM" value={fmtMoney(o.kpis.avg_winning_cpm, cur)} tip={d.avg_winning_cpm}
              sub={o.price_basis === "winning_bid" ? "From winning bids" : undefined} />
            <Metric label="Revenue / 1,000 opps (RPM)" value={fmtMoney(o.kpis.rpm, cur, 3)} tip={d.rpm}
              sub={o.kpis.revenue != null ? `${fmtMoney(o.kpis.revenue, cur)} total revenue` : "Revenue unavailable"} />
            <Metric label="Avg bids / auction" value={fmtNum(o.kpis.avg_bids, 2)} tip={d.avg_bids}
              sub={o.kpis.avg_bids == null ? "Bid counts unavailable" : undefined} />
            <Metric label="No-fill rate" value={fmtPct(o.kpis.no_fill_rate)} tip={d.no_fill_rate} />
          </div>

          {o.timeseries.length > 0 ? (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title={`Revenue per 1,000 opportunities (${o.timeseries_granularity ?? "day"})`} subtitle="RPM by period, UTC">
                <TrendChart data={o.timeseries} xKey="period" yKey="rpm" name="RPM" format={(v) => fmtMoney(v, cur, 2)} />
              </Card>
              <Card title={`Fill rate (${o.timeseries_granularity ?? "day"})`} subtitle="Filled ÷ eligible opportunities">
                <TrendChart data={o.timeseries} xKey="period" yKey="fill_rate" name="Fill rate" format={(v) => fmtPct(v, 0)} color={C.series2} />
              </Card>
            </div>
          ) : (
            <Notice tone="warn">Performance over time is unavailable: the dataset has no timestamps.</Notice>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Current floor distribution" subtitle="Share of opportunities by existing floor band (CPM)">
              {o.floor_distribution.length ? (
                <SimpleBars data={o.floor_distribution} xKey="floor_band" yKey="share" name="Share of opportunities"
                  format={(v) => fmtPct(v, 0)} />
              ) : (
                <Notice tone="warn">No existing floor recorded — floor distribution unavailable.</Notice>
              )}
            </Card>
            <Card title="RPM by inventory type" subtitle="Revenue per 1,000 opportunities">
              {o.by_inventory_type.length ? (
                <SimpleBars data={o.by_inventory_type} xKey="inventory_type" yKey="rpm" name="RPM" format={(v) => fmtMoney(v, cur, 2)} />
              ) : (
                <Notice tone="warn">Inventory type is not mapped in this dataset.</Notice>
              )}
            </Card>
          </div>

          <Card title="Performance by placement" subtitle="Sorted by revenue. Open Inventory Intelligence to filter and drill down."
            actions={<Link to="/inventory" className="text-xs font-medium text-navy underline">Explore segments →</Link>}>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr>
                    <Th>Placement</Th>
                    <Th right>Opportunities</Th>
                    <Th right tip={d.fill_rate}>Fill rate</Th>
                    <Th right tip={d.avg_winning_cpm}>Avg CPM</Th>
                    <Th right tip={d.rpm}>RPM</Th>
                    <Th right tip={d.avg_bids}>Bids / auction</Th>
                    <Th right>Revenue</Th>
                  </tr>
                </thead>
                <tbody>
                  {o.top_segments.map((s) => (
                    <tr key={s.placement_id}>
                      <Td>{s.placement_id}</Td>
                      <Td right>{fmtInt(s.opportunities)}</Td>
                      <Td right>{fmtPct(s.fill_rate)}</Td>
                      <Td right>{fmtMoney(s.avg_winning_cpm, cur)}</Td>
                      <Td right>{fmtMoney(s.rpm, cur, 3)}</Td>
                      <Td right>{fmtNum(s.avg_bids, 1)}</Td>
                      <Td right>{fmtMoney(s.revenue, cur)}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="What this dataset supports" subtitle="Analyses are enabled only when the required fields exist.">
            <div className="flex flex-wrap gap-1.5">
              {o.capabilities.map((c) => (
                <Badge key={c.key} tone={c.level === "full" ? "good" : c.level === "partial" ? "warn" : "bad"} title={c.detail}>
                  {c.level === "full" ? "✓" : c.level === "partial" ? "◐" : "✕"} {c.label}
                </Badge>
              ))}
            </div>
          </Card>
        </div>
      )}
    </>
  );
}

function Workflow() {
  return (
    <ol className="grid gap-3 md:grid-cols-4">
      {STEPS.map((s) => (
        <li key={s.n}>
          <Link to={s.to} className="block h-full rounded-lg border border-line bg-surface px-4 py-3 hover:border-ink2/40">
            <div className="flex items-center gap-2 text-sm font-semibold text-ink">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-navy text-[11px] text-white">{s.n}</span>
              {s.title}
            </div>
            <p className="mt-1 text-xs text-ink2">{s.body}</p>
          </Link>
        </li>
      ))}
    </ol>
  );
}
