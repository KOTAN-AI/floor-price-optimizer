import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import type { Candidate, Constraints, Dimensions, Filters, Objective, ObjectivePreset, SimulationResult } from "../api/types";
import { MultiSelect } from "../components/MultiSelect";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Notice,
  PageHeader,
  SourceBadge,
  Spinner,
  Td,
  Th,
  cx,
  inputCls,
} from "../components/ui";
import { C, axisProps, gridProps } from "../lib/chartTheme";
import { fmtInt, fmtMoney, fmtNum, fmtPct, fmtPp, fmtSignedPct, segmentText } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

const DEFAULT_SEGMENT: Filters = { placement_id: ["nw-article-native"], country: ["US"] };

interface Form {
  currentFloor: string;
  rangeMin: string;
  rangeMax: string;
  rangeStep: string;
  objective: Objective;
  minFill: string; // percent
  maxDecline: string; // pp, blank = preset
  maxChange: string; // %, blank = preset
  minObs: string;
  floorMin: string;
  floorMax: string;
  method: "auto" | "replay" | "model";
}

const num = (s: string): number | null => (s.trim() === "" || Number.isNaN(Number(s)) ? null : Number(s));

export function SimulatorPage() {
  const { active, handoff, setHandoff } = useDatasets();
  const navigate = useNavigate();
  const id = active?.dataset_id;
  const dims = useAsync<Dimensions>(() => (id ? api.dimensions(id) : null), [id]);
  const presets = useAsync<ObjectivePreset[]>(() => api.objectives(), []);

  const [filters, setFilters] = useState<Filters>(() => handoff?.filters ?? {});
  const [form, setForm] = useState<Form>(() => ({
    currentFloor: handoff?.currentFloor != null ? handoff.currentFloor.toFixed(2) : "",
    rangeMin: "", rangeMax: "", rangeStep: "",
    objective: "balanced", minFill: "0", maxDecline: "", maxChange: "", minObs: "1000",
    floorMin: "0", floorMax: "", method: "auto",
  }));
  const [result, setResult] = useState<SimulationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const seq = useRef(0);

  // Default segment for the demo dataset when nothing was handed over.
  useEffect(() => {
    if (!handoff && dims.data && !Object.keys(filters).length) {
      const placements = dims.data.dimensions.find((d) => d.key === "placement_id")?.values.map((v) => v.value) ?? [];
      if (placements.includes(DEFAULT_SEGMENT.placement_id[0])) setFilters(DEFAULT_SEGMENT);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dims.data]);

  const constraints = (): Constraints => ({
    objective: form.objective,
    min_fill_rate: (num(form.minFill) ?? 0) / 100,
    max_fill_decline_pp: num(form.maxDecline),
    max_floor_change_pct: num(form.maxChange),
    floor_min: num(form.floorMin) ?? 0,
    floor_max: num(form.floorMax),
    min_observations: num(form.minObs) ?? 0,
  });

  const run = async () => {
    if (!id) return;
    const mySeq = ++seq.current;
    setRunning(true);
    setError(null);
    setSaved(null);
    try {
      const r = await api.simulate({
        dataset_id: id,
        filters,
        current_floor: num(form.currentFloor),
        floor_range_min: num(form.rangeMin),
        floor_range_max: num(form.rangeMax),
        floor_range_step: num(form.rangeStep),
        method: form.method,
        constraints: constraints(),
      });
      if (mySeq === seq.current) setResult(r);
    } catch (e) {
      if (mySeq === seq.current) {
        setError((e as Error).message);
        setResult(null);
      }
    } finally {
      if (mySeq === seq.current) setRunning(false);
    }
  };

  // Re-run automatically (debounced) whenever the segment or any control changes.
  useEffect(() => {
    if (!id) return;
    const t = setTimeout(run, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, JSON.stringify(filters), JSON.stringify(form)]);

  if (!active) {
    return (
      <>
        <PageHeader title="Floor Simulator" />
        <EmptyState title="Load a dataset first" action={<Button onClick={() => navigate("/data")}>Go to Auction Data</Button>} />
      </>
    );
  }

  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });
  const preset = presets.data?.find((p) => p.objective === form.objective);
  const cur = active.currency;

  const savePolicy = async () => {
    if (!result) return;
    const rec = result.recommendation;
    try {
      const p = await api.createPolicy({
        dataset_id: active.dataset_id, name: `${rec.segment_label} — ${rec.objective}`, segment: rec.segment,
        floor: rec.recommended_floor, baseline_floor: rec.current_floor,
        source: { method: result.method.method, objective: rec.objective, expected: rec.expected },
      });
      setSaved(`Saved draft policy ${p.policy_id}. Activate it on the API & Integration page (demo only).`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <>
      <PageHeader
        title="Floor Simulator"
        subtitle="Evaluate candidate floors for a segment against an explicit objective and constraints. The recommendation maximises estimated revenue per 1,000 opportunities — never CPM alone."
        actions={result && <SourceBadge source={result.data_source} kind={result.result_kind} />}
      />
      <div className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="Segment">
            <div className="flex flex-wrap gap-1.5">
              {dims.data?.dimensions.map((d) => (
                <MultiSelect key={d.key} label={d.label} options={d.values} value={filters[d.key] ?? []}
                  onChange={(v) => { setHandoff(null); setFilters({ ...filters, [d.key]: v }); }} />
              ))}
            </div>
            <p className="mt-2 text-xs text-muted">{segmentText(filters)}</p>
          </Card>
          <Card title="Floors">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Current floor (CPM)" hint="Blank = median observed floor">
                <input aria-label="Current floor" type="number" step="0.05" min="0" className={inputCls} value={form.currentFloor} onChange={set("currentFloor")} placeholder={result ? result.current_floor.toFixed(2) : "auto"} />
              </Field>
              <Field label="Method" tip="Auto uses offline bid replay when the data contains per-auction bids, otherwise a trained model.">
                <select aria-label="Method" className={inputCls} value={form.method} onChange={set("method")}>
                  <option value="auto">Auto</option>
                  <option value="replay">Bid replay</option>
                  <option value="model">Trained model</option>
                </select>
              </Field>
              <Field label="Candidate min"><input aria-label="Candidate min" type="number" step="0.05" min="0" className={inputCls} value={form.rangeMin} onChange={set("rangeMin")} placeholder="0" /></Field>
              <Field label="Candidate max"><input aria-label="Candidate max" type="number" step="0.05" min="0" className={inputCls} value={form.rangeMax} onChange={set("rangeMax")} placeholder="auto" /></Field>
              <Field label="Step"><input aria-label="Step" type="number" step="0.01" min="0.01" className={inputCls} value={form.rangeStep} onChange={set("rangeStep")} placeholder="auto" /></Field>
            </div>
          </Card>
          <Card title="Objective">
            <div className="space-y-1.5" role="radiogroup" aria-label="Objective">
              {(presets.data ?? []).map((p) => (
                <label key={p.objective} className={cx("block cursor-pointer rounded-md border px-3 py-2", form.objective === p.objective ? "border-navy bg-info-bg/60" : "border-line")}>
                  <input type="radio" name="objective" className="mr-1.5" checked={form.objective === p.objective}
                    onChange={() => setForm({ ...form, objective: p.objective, maxDecline: "", maxChange: "" })} />
                  <span className="text-sm font-semibold">{p.label}</span>
                  <p className="mt-0.5 text-xs text-ink2">{p.summary}</p>
                </label>
              ))}
            </div>
          </Card>
          <Card title="Constraints" subtitle="Blank fields use the objective's preset.">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Min fill rate (%)" tip="Hard floor on estimated fill, in absolute terms.">
                <input aria-label="Min fill rate" type="number" min="0" max="100" className={inputCls} value={form.minFill} onChange={set("minFill")} />
              </Field>
              <Field label="Max fill decline (pp)" tip="Largest allowed drop in estimated fill vs the current floor. Hard cap 25 pp.">
                <input aria-label="Max fill decline" type="number" min="0" className={inputCls} value={form.maxDecline} onChange={set("maxDecline")} placeholder={preset ? String(preset.max_fill_decline_pp) : ""} />
              </Field>
              <Field label="Max floor change (%)" tip="Largest allowed move from the current floor in one update.">
                <input aria-label="Max floor change" type="number" min="0" className={inputCls} value={form.maxChange} onChange={set("maxChange")} placeholder={preset ? String(preset.max_floor_change_pct) : ""} />
              </Field>
              <Field label="Min observations" tip="Below this, the policy engine keeps the baseline.">
                <input aria-label="Min observations" type="number" min="0" className={inputCls} value={form.minObs} onChange={set("minObs")} />
              </Field>
              <Field label="Floor lower bound"><input aria-label="Floor lower bound" type="number" min="0" step="0.05" className={inputCls} value={form.floorMin} onChange={set("floorMin")} /></Field>
              <Field label="Floor upper bound"><input aria-label="Floor upper bound" type="number" min="0" step="0.05" className={inputCls} value={form.floorMax} onChange={set("floorMax")} placeholder="none" /></Field>
            </div>
          </Card>
        </div>

        <div className="min-w-0 space-y-4">
          {error && <ErrorBanner message={error} onRetry={run} />}
          {running && !result && <Spinner label="Evaluating candidate floors…" />}
          {result && (
            <div className={cx("space-y-4 transition-opacity", running && "opacity-60")}>
              <RecommendationCard r={result} currency={cur}
                onPlan={() => { setHandoff({ filters: result.recommendation.segment, currentFloor: result.recommendation.current_floor, treatmentFloor: result.recommendation.recommended_floor }); navigate("/experiments"); }}
                onSave={savePolicy} saved={saved} />
              <CurveCharts r={result} currency={cur} />
              <MethodCard r={result} currency={cur} />
              <CandidateTable r={result} currency={cur} />
            </div>
          )}
        </div>
      </div>
    </>
  );
}

function RecommendationCard({ r, currency, onPlan, onSave, saved }: {
  r: SimulationResult; currency: string; onPlan: () => void; onSave: () => void; saved: string | null;
}) {
  const rec = r.recommendation;
  const changed = rec.action === "change_floor";
  const e = rec.expected;
  const b = rec.baseline;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-xs font-medium uppercase tracking-wide text-muted">Recommendation · {rec.segment_label}</div>
          <div className="mt-1 flex items-baseline gap-3">
            <span className="text-3xl font-semibold tabular-nums text-ink">{fmtMoney(rec.recommended_floor, currency)}</span>
            <span className="text-sm text-ink2">floor (CPM) · current {fmtMoney(rec.current_floor, currency)}</span>
          </div>
          <div className="mt-1.5 flex gap-1.5">
            {changed ? <Badge tone="navy">Change floor</Badge> : <Badge tone="warn">▲ Keep current floor</Badge>}
            <Badge>{r.objective.label} objective</Badge>
            <Badge>{r.method.label}</Badge>
          </div>
        </div>
        <table className="text-sm">
          <thead><tr><Th /><Th right>Current</Th><Th right>{changed ? "Recommended" : "—"}</Th><Th right>Change</Th></tr></thead>
          <tbody>
            <tr><Td className="text-ink2">Fill rate</Td><Td right>{fmtPct(b.fill_rate)}</Td><Td right>{changed ? fmtPct(e.fill_rate) : "—"}</Td><Td right>{changed ? fmtPp(e.delta_fill_pp) : "—"}</Td></tr>
            <tr><Td className="text-ink2">Avg winning CPM</Td><Td right>{fmtMoney(b.avg_cpm, currency)}</Td><Td right>{changed ? fmtMoney(e.avg_cpm, currency) : "—"}</Td><Td right /></tr>
            <tr>
              <Td className="font-medium">RPM</Td><Td right>{fmtMoney(b.rpm, currency, 3)}</Td><Td right>{changed ? fmtMoney(e.rpm, currency, 3) : "—"}</Td>
              <Td right className="font-medium">
                {changed ? fmtSignedPct(e.delta_rpm_pct) : "—"}
                {changed && e.delta_rpm_ci_low_pct != null && (
                  <div className="text-[11px] font-normal text-muted">95% CI {fmtSignedPct(e.delta_rpm_ci_low_pct)} to {fmtSignedPct(e.delta_rpm_ci_high_pct)}</div>
                )}
              </Td>
            </tr>
          </tbody>
        </table>
      </div>
      <div className="mt-3 rounded-md bg-plane px-3 py-2 text-sm text-ink">
        <span className="font-semibold">Why: </span>{rec.reason}
      </div>
      <p className="mt-2 text-xs text-ink2"><span className="font-medium">Fallback:</span> {rec.fallback}</p>
      {rec.limitations.length > 0 && (
        <ul className="mt-1 list-disc pl-4 text-xs text-ink2">{rec.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button onClick={onPlan} disabled={!changed}>Plan an experiment for this change →</Button>
        <Button variant="secondary" onClick={onSave} disabled={!changed}>Save as draft policy</Button>
        {!changed && <span className="text-xs text-muted">No change recommended — nothing to test or save.</span>}
      </div>
      {saved && <div className="mt-2"><Notice tone="good">{saved}</Notice></div>}
    </Card>
  );
}

interface CurvePoint {
  floor: number;
  rpm: number | null;
  fill: number | null;
  band: [number, number] | null;
  eligible: boolean;
}

/** Dot coloured by whether the candidate satisfies every constraint (grey = violates one). */
function eligibilityDot(color: string) {
  return function Dot(props: { cx?: number; cy?: number; payload?: CurvePoint; index?: number }) {
    const { cx, cy, payload, index } = props;
    if (cx == null || cy == null || !payload || payload.rpm == null) return <g key={`d${index}`} />;
    return <circle key={`d${index}`} cx={cx} cy={cy} r={3.5} fill={payload.eligible ? color : C.muted} stroke={C.surface} strokeWidth={1.5} />;
  };
}

function CurveCharts({ r, currency }: { r: SimulationResult; currency: string }) {
  const rec = r.recommendation;
  const base = rec.baseline.rpm;
  const data: CurvePoint[] = useMemo(() => r.candidates.map((c: Candidate) => {
    const ok = c.evaluable;
    const band: [number, number] | null = ok && c.delta_rpm_ci_low_pct != null && c.delta_rpm_ci_high_pct != null
      ? [base * (1 + c.delta_rpm_ci_low_pct / 100), base * (1 + c.delta_rpm_ci_high_pct / 100)] : null;
    return {
      floor: c.floor,
      rpm: ok ? c.rpm : null,
      fill: ok ? c.fill_rate : null,
      band,
      eligible: c.eligible || c.is_baseline,
    };
  }), [r, base]);
  const minFill = Number(rec.constraints.min_fill_rate ?? 0);
  const declineFloor = rec.baseline.fill_rate - Number(rec.constraints.max_fill_decline_pp ?? 0) / 100;
  const refs = (
    <>
      <ReferenceLine x={rec.current_floor} stroke={C.ink2} strokeWidth={1} label={{ value: "Current", position: "insideTopLeft", fill: C.ink2, fontSize: 11 }} />
      {rec.action === "change_floor" && (
        <ReferenceLine x={rec.recommended_floor} stroke={C.ink} strokeWidth={1.5} label={{ value: "Recommended", position: "insideTopRight", fill: C.ink, fontSize: 11 }} />
      )}
    </>
  );
  const tooltip = (
    <Tooltip content={({ active, payload, label }) => {
      if (!active || !payload?.length) return null;
      const c = r.candidates.find((x) => x.floor === label);
      if (!c) return null;
      return (
        <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-md">
          <div className="font-medium">Floor {fmtMoney(c.floor, currency)}</div>
          <div>RPM {fmtMoney(c.rpm, currency, 3)} ({fmtSignedPct(c.delta_rpm_pct)})</div>
          <div>Fill {fmtPct(c.fill_rate)} ({fmtPp(c.delta_fill_pp)})</div>
          <div className="mt-1 text-ink2">{c.is_baseline ? "Current floor" : c.eligible ? "✓ Eligible" : c.violations.map((v) => v.message).join(" ") || "Evidence too weak"}</div>
        </div>
      );
    }} />
  );
  return (
    <Card title="Candidate floors" subtitle="Blue points satisfy every constraint; grey points violate at least one. The shaded band is the 95% interval of the RPM change (replay only).">
      <div className="text-xs font-medium text-ink2">Estimated revenue per 1,000 opportunities (RPM)</div>
      <div style={{ height: 240 }} role="img" aria-label="RPM by candidate floor">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 16, right: 16, bottom: 0, left: 0 }} syncId="floors">
            <CartesianGrid {...gridProps} />
            <XAxis dataKey="floor" type="number" domain={["dataMin", "dataMax"]} {...axisProps} tickFormatter={(v: number) => fmtNum(v, 2)} />
            <YAxis {...axisProps} width={60} tickFormatter={(v: number) => fmtMoney(v, currency, 2)} domain={["auto", "auto"]} />
            {tooltip}
            <Area dataKey="band" stroke="none" fill={C.ciBand} fillOpacity={0.7} isAnimationActive={false} connectNulls />
            <Line dataKey="rpm" stroke={C.series1} strokeWidth={2} dot={eligibilityDot(C.series1)} activeDot={false} isAnimationActive={false} connectNulls />
            {refs}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-3 text-xs font-medium text-ink2">Estimated fill rate</div>
      <div style={{ height: 180 }} role="img" aria-label="Fill rate by candidate floor">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 16, right: 16, bottom: 14, left: 0 }} syncId="floors">
            <CartesianGrid {...gridProps} />
            <XAxis dataKey="floor" type="number" domain={["dataMin", "dataMax"]} {...axisProps} tickFormatter={(v: number) => fmtNum(v, 2)}
              label={{ value: `Candidate floor (CPM, ${currency})`, position: "insideBottom", offset: -2, fill: C.axis, fontSize: 11 }} />
            <YAxis {...axisProps} width={60} tickFormatter={(v: number) => fmtPct(v, 0)} domain={[0, 1]} />
            {tooltip}
            <Line dataKey="fill" stroke={C.series2} strokeWidth={2} dot={eligibilityDot(C.series2)} activeDot={false} isAnimationActive={false} connectNulls />
            {minFill > 0 && <ReferenceLine y={minFill} stroke={C.critical} strokeWidth={1} label={{ value: "Min fill", position: "insideBottomLeft", fill: C.ink2, fontSize: 11 }} />}
            {declineFloor > 0 && <ReferenceLine y={declineFloor} stroke={C.warning} strokeWidth={1} label={{ value: "Max decline limit", position: "insideBottomRight", fill: C.ink2, fontSize: 11 }} />}
            {refs}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}

function MethodCard({ r, currency }: { r: SimulationResult; currency: string }) {
  const rc = r.reconciliation;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title={`Method: ${r.method.label}`} subtitle={r.method.model_id ? `Model ${r.method.model_id} (v${r.method.model_version})` : r.method.replay_mode?.replace(/_/g, " ")}>
        <p className="text-sm text-ink2">{r.method.description}</p>
        <div className="mt-2 text-xs font-semibold text-ink">Assumptions &amp; limits</div>
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-ink2">{r.method.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        <p className="mt-2 text-xs text-muted">
          Estimates are {r.result_kind === "model_prediction" ? "model predictions" : "simulated scenarios"}, not realised revenue.
          Historical auctions under one floor cannot reveal how bidders would respond to another.
        </p>
      </Card>
      <Card title="Segment evidence" subtitle="Observed history for this segment">
        <table className="w-full">
          <tbody>
            <tr><Td className="text-ink2">Opportunities (observations)</Td><Td right>{fmtInt(r.observed.opportunities)}</Td></tr>
            <tr><Td className="text-ink2">Observed fill rate</Td><Td right>{fmtPct(r.observed.fill_rate)}</Td></tr>
            <tr><Td className="text-ink2">Observed avg winning CPM</Td><Td right>{fmtMoney(r.observed.avg_winning_cpm, currency)}</Td></tr>
            <tr><Td className="text-ink2">Observed RPM</Td><Td right>{fmtMoney(r.observed.rpm, currency, 3)}</Td></tr>
            {r.observed_floor_range && <tr><Td className="text-ink2">Observed floor range (p2–p98)</Td><Td right>{fmtNum(r.observed_floor_range[0])}–{fmtNum(r.observed_floor_range[1])}</Td></tr>}
          </tbody>
        </table>
        {rc && (
          <div className="mt-3">
            <Notice tone={rc.rpm_gap_pct != null && Math.abs(rc.rpm_gap_pct) < 1 ? "good" : "warn"} title="Replay reconciliation">
              Replaying each auction at its own historical floor gives RPM {fmtMoney(rc.replayed_rpm, currency, 3)} vs {fmtMoney(rc.observed_rpm, currency, 3)} recorded
              ({fmtSignedPct(rc.rpm_gap_pct, 2)}). {rc.note}
            </Notice>
          </div>
        )}
      </Card>
    </div>
  );
}

function CandidateTable({ r, currency }: { r: SimulationResult; currency: string }) {
  return (
    <Card title="All candidates" subtitle="Every candidate evaluated, with the constraint each one violates.">
      <div className="max-h-[420px] overflow-auto">
        <table className="w-full">
          <thead className="sticky top-0 bg-surface">
            <tr>
              <Th right>Floor</Th><Th right>Fill</Th><Th right>Avg CPM</Th><Th right>RPM</Th>
              <Th right tip="Change in RPM vs the current floor, with 95% interval (replay only).">Δ RPM</Th>
              <Th right>Δ Fill</Th><Th right tip="Observations that directly support this estimate.">Support</Th><Th>Status</Th>
            </tr>
          </thead>
          <tbody>
            {r.candidates.map((c) => (
              <tr key={c.floor} className={cx(c.floor === r.recommendation.recommended_floor && r.recommendation.action === "change_floor" && "bg-info-bg/60")}>
                <Td right className="font-medium">{fmtNum(c.floor)}</Td>
                <Td right>{c.evaluable ? fmtPct(c.fill_rate) : "—"}</Td>
                <Td right>{c.evaluable ? fmtMoney(c.avg_cpm, currency) : "—"}</Td>
                <Td right>{c.evaluable ? fmtMoney(c.rpm, currency, 3) : "—"}</Td>
                <Td right>
                  {c.is_baseline ? "baseline" : c.evaluable ? fmtSignedPct(c.delta_rpm_pct) : "—"}
                  {!c.is_baseline && c.evaluable && c.delta_rpm_ci_low_pct != null && (
                    <span className="block text-[10px] text-muted">{fmtSignedPct(c.delta_rpm_ci_low_pct)} … {fmtSignedPct(c.delta_rpm_ci_high_pct)}</span>
                  )}
                </Td>
                <Td right>{c.is_baseline || !c.evaluable ? "—" : fmtPp(c.delta_fill_pp)}</Td>
                <Td right>{fmtInt(c.support_obs)}</Td>
                <Td className="text-xs">
                  {c.is_baseline ? <Badge>Current</Badge> : c.eligible ? <Badge tone="good">✓ Eligible</Badge> : (
                    <span className="text-ink2">
                      {c.violations.map((v) => v.message).join(" ") || "Improvement below the objective's evidence threshold."}
                    </span>
                  )}
                  {c.notes.map((n) => <span key={n} className="block text-[11px] text-muted">{n}</span>)}
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
