import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Dimensions, Filters, SegmentDetail, SegmentRow, SegmentsResponse } from "../api/types";
import { SimpleBars, TrendChart } from "../components/charts";
import { MultiSelect } from "../components/MultiSelect";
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
  cx,
  inputCls,
} from "../components/ui";
import { C } from "../lib/chartTheme";
import { DIMENSION_LABELS, fmtInt, fmtMoney, fmtNum, fmtPct, segmentText } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

type SortKey = "revenue" | "opportunities" | "fill_rate" | "avg_winning_cpm" | "rpm" | "avg_bids";
const DIMS = ["publisher_id", "placement_id", "inventory_type", "device_type", "country"];
const FLAG_TONE: Record<string, "warn" | "info" | "bad" | "neutral"> = {
  insufficient_data: "bad",
  low_fill_high_price: "warn",
  low_fill: "warn",
  high_fill_low_price: "info",
  low_participation: "warn",
  volatile: "neutral",
};

export function InventoryPage() {
  const { active, setHandoff } = useDatasets();
  const navigate = useNavigate();
  const [groupBy, setGroupBy] = useState<string[]>(["placement_id", "country"]);
  const [filters, setFilters] = useState<Filters>({});
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "revenue", desc: true });
  const [flagFilter, setFlagFilter] = useState("");
  const [selected, setSelected] = useState<SegmentRow | null>(null);

  const id = active?.dataset_id;
  const dims = useAsync<Dimensions>(() => (id ? api.dimensions(id) : null), [id]);
  const segs = useAsync<SegmentsResponse>(
    () => (id && groupBy.length ? api.segments(id, groupBy, filters, start || undefined, end || undefined) : null),
    [id, groupBy.join(","), JSON.stringify(filters), start, end],
  );

  const rows = useMemo(() => {
    let r = segs.data?.segments ?? [];
    if (flagFilter) r = r.filter((s) => s.flags.some((f) => f.key === flagFilter));
    const k = sort.key;
    return [...r].sort((a, b) => {
      const av = (a[k] as number | null) ?? -Infinity;
      const bv = (b[k] as number | null) ?? -Infinity;
      return sort.desc ? bv - av : av - bv;
    });
  }, [segs.data, sort, flagFilter]);

  if (!active) {
    return (
      <>
        <PageHeader title="Inventory Intelligence" />
        <EmptyState title="Load a dataset first" action={<Button onClick={() => navigate("/data")}>Go to Auction Data</Button>} />
      </>
    );
  }

  const cur = active.currency;
  const available = dims.data?.dimensions.map((d) => d.key) ?? [];
  const groupOptions = [...available, ...(dims.data?.derived_dimensions.map((d) => d.key) ?? [])];
  const segFilters = (s: SegmentRow): Filters => {
    const f: Filters = { ...filters };
    for (const g of groupBy) if (DIMS.includes(g) && s[g] != null) f[g] = [String(s[g])];
    return f;
  };
  const canDrill = (s: SegmentRow) => groupBy.every((g) => DIMS.includes(g)) && s.opportunities > 0;

  const header = (k: SortKey, label: string, tip?: string) => (
    <Th right tip={tip}>
      <button className="uppercase" onClick={() => setSort({ key: k, desc: sort.key === k ? !sort.desc : true })}>
        {label}{sort.key === k ? (sort.desc ? " ↓" : " ↑") : ""}
      </button>
    </Th>
  );

  return (
    <>
      <PageHeader
        title="Inventory Intelligence"
        subtitle="Explore performance by segment. Flags describe observed patterns relative to the current selection; they are descriptive, not causal."
        actions={<SourceBadge source={segs.data?.data_source} />}
      />
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <div className="mb-1 text-xs font-medium text-ink2">Group by</div>
            <div className="flex flex-wrap gap-1">
              {groupOptions.map((g) => (
                <button key={g} type="button" aria-pressed={groupBy.includes(g)}
                  onClick={() => { setSelected(null); setGroupBy(groupBy.includes(g) ? groupBy.filter((x) => x !== g) : [...groupBy, g]); }}
                  className={cx("rounded-md border px-2 py-1 text-xs", groupBy.includes(g) ? "border-navy bg-navy text-white" : "border-line bg-white text-ink2 hover:border-ink2/40")}>
                  {DIMENSION_LABELS[g] ?? g}
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {dims.data?.dimensions.map((d) => (
            <MultiSelect key={d.key} label={d.label} options={d.values} value={filters[d.key] ?? []}
              onChange={(v) => { setSelected(null); setFilters({ ...filters, [d.key]: v }); }} />
          ))}
          {dims.data?.date_range && (
            <div className="flex items-center gap-1 text-sm">
              <input aria-label="Start date" type="date" className={cx(inputCls, "w-auto py-1")} value={start}
                min={dims.data.date_range.start} max={dims.data.date_range.end} onChange={(e) => setStart(e.target.value)} />
              <span className="text-muted">–</span>
              <input aria-label="End date" type="date" className={cx(inputCls, "w-auto py-1")} value={end}
                min={dims.data.date_range.start} max={dims.data.date_range.end} onChange={(e) => setEnd(e.target.value)} />
            </div>
          )}
          <select aria-label="Flag filter" className={cx(inputCls, "w-auto py-1")} value={flagFilter} onChange={(e) => setFlagFilter(e.target.value)}>
            <option value="">All segments</option>
            <option value="low_fill_high_price">Low fill, high price</option>
            <option value="high_fill_low_price">High fill, low price</option>
            <option value="low_fill">Low fill</option>
            <option value="low_participation">Low bid participation</option>
            <option value="volatile">Variable performance</option>
            <option value="insufficient_data">Insufficient observations</option>
          </select>
          {(Object.values(filters).some((v) => v.length) || start || end) && (
            <Button variant="ghost" onClick={() => { setFilters({}); setStart(""); setEnd(""); }}>Reset filters</Button>
          )}
        </div>
      </Card>

      {segs.error && <div className="mt-3"><ErrorBanner message={segs.error} onRetry={segs.reload} /></div>}
      {!groupBy.length && <div className="mt-3"><Notice tone="info">Choose at least one dimension to group by.</Notice></div>}

      {segs.data && (
        <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-5">
          <Metric label="Opportunities in selection" value={fmtInt(segs.data.overall.opportunities)} />
          <Metric label="Fill rate" value={fmtPct(segs.data.overall.fill_rate)} />
          <Metric label="Avg winning CPM" value={fmtMoney(segs.data.overall.avg_winning_cpm, cur)} />
          <Metric label="RPM" value={fmtMoney(segs.data.overall.rpm, cur, 3)} tip="Revenue per 1,000 opportunities." />
          <Metric label="Segments" value={fmtInt(segs.data.total_segments)} sub={`${rows.length} shown`} />
        </div>
      )}

      <div className={cx("mt-4 grid gap-4", selected && "2xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]")}>
        <Card title="Segments" subtitle={`Click a row to drill down. Segments under ${fmtInt(segs.data?.min_segment_obs ?? 1000)} opportunities are flagged as insufficient.`}>
          {segs.loading && !segs.data ? <Spinner /> : (
            <div className="max-h-[560px] overflow-auto">
              <table className="w-full">
                <thead className="sticky top-0 bg-surface">
                  <tr>
                    {groupBy.map((g) => <Th key={g}>{DIMENSION_LABELS[g] ?? g}</Th>)}
                    {header("opportunities", "Opps")}
                    {header("fill_rate", "Fill")}
                    {header("avg_winning_cpm", "Avg CPM")}
                    {header("rpm", "RPM", "Revenue per 1,000 opportunities")}
                    {header("avg_bids", "Bids")}
                    {header("revenue", "Revenue")}
                    <Th>Observations</Th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.segment_key}
                      onClick={() => canDrill(s) && setSelected(s)}
                      className={cx(canDrill(s) && "cursor-pointer hover:bg-plane", selected?.segment_key === s.segment_key && "bg-info-bg/60")}>
                      {groupBy.map((g) => <Td key={g} className="whitespace-nowrap">{String(s[g] ?? "—")}</Td>)}
                      <Td right className={s.opportunities < (segs.data?.min_segment_obs ?? 1000) ? "text-bad-ink" : ""}>{fmtInt(s.opportunities)}</Td>
                      <Td right>{fmtPct(s.fill_rate)}</Td>
                      <Td right>{fmtMoney(s.avg_winning_cpm, cur)}</Td>
                      <Td right>{fmtMoney(s.rpm, cur, 3)}</Td>
                      <Td right>{fmtNum(s.avg_bids, 1)}</Td>
                      <Td right>{fmtMoney(s.revenue, cur)}</Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          {s.flags.map((f) => <Badge key={f.key} tone={FLAG_TONE[f.key] ?? "neutral"} title={f.detail}>{f.label}</Badge>)}
                        </div>
                      </Td>
                    </tr>
                  ))}
                  {!rows.length && <tr><Td className="text-ink2">No segments match.</Td></tr>}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        {selected && (
          <SegmentDrill
            datasetId={active.dataset_id}
            filters={segFilters(selected)}
            currency={cur}
            onClose={() => setSelected(null)}
            onSimulate={(f, floor) => { setHandoff({ filters: f, currentFloor: floor }); navigate("/simulator"); }}
          />
        )}
      </div>
    </>
  );
}

function SegmentDrill({ datasetId, filters, currency, onClose, onSimulate }: {
  datasetId: string;
  filters: Filters;
  currency: string;
  onClose: () => void;
  onSimulate: (f: Filters, floor?: number) => void;
}) {
  const d = useAsync<SegmentDetail>(() => api.segmentDetail(datasetId, filters), [datasetId, JSON.stringify(filters)]);
  return (
    <Card
      title="Segment detail"
      subtitle={segmentText(filters)}
      actions={<Button variant="ghost" onClick={onClose} aria-label="Close detail">✕</Button>}
    >
      {d.loading && !d.data && <Spinner />}
      {d.error && <ErrorBanner message={d.error} />}
      {d.data && (
        <div className="space-y-3">
          {d.data.warnings.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            <Metric label="Opportunities" value={fmtInt(d.data.kpis.opportunities)} />
            <Metric label="Fill" value={fmtPct(d.data.kpis.fill_rate)} />
            <Metric label="Avg CPM" value={fmtMoney(d.data.kpis.avg_winning_cpm, currency)} />
            <Metric label="RPM" value={fmtMoney(d.data.kpis.rpm, currency, 3)} />
          </div>
          {d.data.floor_stats && (
            <p className="text-xs text-ink2">
              Existing floors: median {fmtMoney(d.data.floor_stats.median, currency)} (p10 {fmtMoney(d.data.floor_stats.p10, currency)},
              p90 {fmtMoney(d.data.floor_stats.p90, currency)}), {d.data.floor_stats.distinct} distinct values.
            </p>
          )}
          {d.data.timeseries.length > 0 && (
            <div>
              <div className="text-xs font-medium text-ink2">Daily RPM</div>
              <TrendChart data={d.data.timeseries} xKey="period" yKey="rpm" name="RPM" format={(v) => fmtMoney(v, currency, 2)} height={160} />
            </div>
          )}
          {d.data.floor_bands.length > 0 && (
            <div>
              <div className="text-xs font-medium text-ink2">RPM by existing floor band (observational — floors are not randomly assigned)</div>
              <SimpleBars data={d.data.floor_bands} xKey="floor_band" yKey="rpm" name="RPM" format={(v) => fmtMoney(v, currency, 2)} height={150} />
            </div>
          )}
          {d.data.bid_count_distribution.length > 0 && (
            <div>
              <div className="text-xs font-medium text-ink2">Bids per auction</div>
              <SimpleBars data={d.data.bid_count_distribution} xKey="bids" yKey="auctions" name="Auctions" format={(v) => fmtInt(v)} height={140} color={C.series2} />
            </div>
          )}
          <Button onClick={() => onSimulate(filters, d.data?.floor_stats?.median)}>Optimise floors for this segment →</Button>
        </div>
      )}
    </Card>
  );
}
