import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Dimensions, Experiment, ExperimentDesign, ExperimentInput, Filters, ObservedExperiments } from "../api/types";
import { TrendChart } from "../components/charts";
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
import { C } from "../lib/chartTheme";
import { fmtDateTime, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSignedPct, segmentText } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

export function ExperimentsPage() {
  const { active, handoff } = useDatasets();
  const navigate = useNavigate();
  const id = active?.dataset_id;
  const dims = useAsync<Dimensions>(() => (id ? api.dimensions(id) : null), [id]);
  const list = useAsync<Experiment[]>(() => api.experiments(), [id]);
  const observed = useAsync<ObservedExperiments>(() => (id ? api.observedExperiments(id) : null), [id]);

  const [filters, setFilters] = useState<Filters>(() => handoff?.filters ?? {});
  const [f, setF] = useState(() => ({
    name: handoff ? `Floor test — ${segmentText(handoff.filters)}` : "",
    baseline: handoff?.currentFloor?.toFixed(2) ?? "",
    treatment: handoff?.treatmentFloor?.toFixed(2) ?? "",
    allocation: "5",
    start: "",
    end: "",
    metric: "rpm",
    mde: "3",
    minFill: "0",
    maxDecline: "5",
    minSamples: "2000",
  }));
  const [design, setDesign] = useState<ExperimentDesign | null>(null);
  const [designErr, setDesignErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const input = (): ExperimentInput | null => {
    if (!id || f.baseline === "" || f.treatment === "") return null;
    return {
      name: f.name || "Untitled experiment",
      dataset_id: id,
      filters,
      baseline_floor: Number(f.baseline),
      treatment_floor: Number(f.treatment),
      treatment_allocation: Number(f.allocation) / 100,
      start_date: f.start || null,
      end_date: f.end || null,
      primary_metric: f.metric as ExperimentInput["primary_metric"],
      minimum_detectable_effect_pct: Number(f.mde),
      rollback: { min_fill_rate: Number(f.minFill) / 100, max_revenue_decline_pct: Number(f.maxDecline), min_samples_before_check: Number(f.minSamples) },
    };
  };

  useEffect(() => {
    const body = input();
    if (!body) { setDesign(null); return; }
    const t = setTimeout(() => {
      api.experimentDesign(body).then((d) => { setDesign(d); setDesignErr(null); }, (e: Error) => { setDesign(null); setDesignErr(e.message); });
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, JSON.stringify(filters), f.baseline, f.treatment, f.allocation, f.mde]);

  if (!active) {
    return (
      <>
        <PageHeader title="Experiments" />
        <EmptyState title="Load a dataset first" action={<Button onClick={() => navigate("/data")}>Go to Auction Data</Button>} />
      </>
    );
  }

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const create = async () => {
    const body = input();
    if (!body) { setError("Baseline and treatment floors are required."); return; }
    setBusy("create"); setError(null);
    try {
      const e = await api.createExperiment(body);
      setSelectedId(e.experiment_id);
      list.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const experiments = (list.data ?? []).filter((e) => e.dataset_id === id);
  const selected = experiments.find((e) => e.experiment_id === selectedId) ?? experiments[0] ?? null;
  const cur = active.currency;

  const runSim = async (exp: Experiment) => {
    setBusy(exp.experiment_id); setError(null);
    try {
      await api.simulateExperiment(exp.experiment_id);
      setSelectedId(exp.experiment_id);
      list.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Experiments"
        subtitle="Plan a randomised control-vs-treatment test before changing floors on real traffic. In this demo, experiments are configured and simulated on historical bids — no live traffic is routed and no real floor is changed."
      />
      {error && <div className="mb-3"><ErrorBanner message={error} /></div>}
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card title="1 · Configure" subtitle="Configuration only — nothing runs until you simulate it.">
          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2"><Field label="Experiment name"><input aria-label="Experiment name" className={inputCls} value={f.name} onChange={set("name")} placeholder="e.g. Native US — lower floor" /></Field></div>
            <div className="col-span-2">
              <div className="mb-1 text-xs font-medium text-ink2">Target inventory segment</div>
              <div className="flex flex-wrap gap-1.5">
                {dims.data?.dimensions.map((d) => (
                  <MultiSelect key={d.key} label={d.label} options={d.values} value={filters[d.key] ?? []} onChange={(v) => setFilters({ ...filters, [d.key]: v })} />
                ))}
              </div>
            </div>
            <Field label="Baseline floor (control)"><input aria-label="Baseline floor" type="number" step="0.05" min="0" className={inputCls} value={f.baseline} onChange={set("baseline")} /></Field>
            <Field label="Candidate floor (treatment)"><input aria-label="Treatment floor" type="number" step="0.05" min="0" className={inputCls} value={f.treatment} onChange={set("treatment")} /></Field>
            <Field label="Treatment traffic (%)" tip="5% is an illustrative conservative default, not a universal recommendation. Smaller allocations limit risk but take longer to reach a conclusion." hint="Max 50%">
              <input aria-label="Treatment allocation" type="number" min="0.5" max="50" step="0.5" className={inputCls} value={f.allocation} onChange={set("allocation")} />
            </Field>
            <Field label="Primary metric">
              <select className={inputCls} value={f.metric} onChange={set("metric")}>
                <option value="rpm">Revenue per 1,000 opportunities</option>
                <option value="fill_rate">Fill rate</option>
                <option value="avg_winning_cpm">Average winning CPM</option>
              </select>
            </Field>
            <Field label="Start date"><input type="date" className={inputCls} value={f.start} onChange={set("start")} /></Field>
            <Field label="End date"><input type="date" className={inputCls} value={f.end} onChange={set("end")} /></Field>
            <Field label="Minimum detectable effect (%)" tip="Smallest relative RPM change the test should reliably detect (80% power, 5% two-sided significance).">
              <input type="number" min="0.1" step="0.5" className={inputCls} value={f.mde} onChange={set("mde")} />
            </Field>
          </div>
          <div className="mt-4 text-xs font-semibold text-ink">Guardrails &amp; rollback conditions</div>
          <div className="mt-1 grid grid-cols-3 gap-3">
            <Field label="Min treatment fill (%)" tip="Roll back if cumulative treatment fill drops below this."><input aria-label="Guardrail min fill" type="number" min="0" max="100" className={inputCls} value={f.minFill} onChange={set("minFill")} /></Field>
            <Field label="Max revenue decline (%)" tip="Roll back if treatment RPM falls more than this below control."><input aria-label="Guardrail max decline" type="number" min="0" max="100" className={inputCls} value={f.maxDecline} onChange={set("maxDecline")} /></Field>
            <Field label="Min treatment auctions before checks" tip="Prevents rollbacks triggered by noise on tiny samples."><input type="number" min="0" className={inputCls} value={f.minSamples} onChange={set("minSamples")} /></Field>
          </div>
          <div className="mt-4">
            <Button onClick={create} disabled={busy !== null || !input()}>{busy === "create" ? "Saving…" : "Save experiment configuration"}</Button>
          </div>
        </Card>

        <Card title="2 · Design check" subtitle="Sample size needed to detect the chosen effect, given this segment's revenue variance and traffic.">
          {!input() && <p className="text-sm text-ink2">Enter baseline and treatment floors to estimate sample size and duration.</p>}
          {designErr && <ErrorBanner message={designErr} />}
          {design && !design.available && <Notice tone="warn">{design.reason}</Notice>}
          {design?.available && (
            <div className="space-y-3">
              <div className="grid grid-cols-3 gap-3">
                <Stat label="Auctions needed (total)" value={fmtInt(design.required_total_auctions)} />
                <Stat label="Treatment auctions" value={fmtInt(design.required_treatment_auctions)} />
                <Stat label="Estimated duration" value={design.estimated_days != null ? `${fmtNum(design.estimated_days, design.estimated_days < 10 ? 1 : 0)} days` : "—"} />
              </div>
              <p className="text-xs text-ink2">
                Baseline RPM {fmtMoney(design.baseline_rpm, cur, 3)}; segment traffic ≈ {fmtInt(design.segment_daily_auctions)} auctions/day. {design.basis}
              </p>
              {design.estimated_days != null && design.estimated_days > 60 && (
                <Notice tone="warn">
                  At {f.allocation}% allocation this test would take about {fmtInt(design.estimated_days)} days to detect a {f.mde}% change. Consider a broader segment, a larger
                  allocation, or a larger minimum detectable effect.
                </Notice>
              )}
              <p className="text-[11px] text-muted">{design.note}</p>
            </div>
          )}
          <div className="mt-4 rounded-md bg-plane px-3 py-2 text-xs text-ink2">
            <strong className="text-ink">Assignment:</strong> each auction is assigned by a deterministic hash of its id and an experiment-specific salt. Assignment cannot depend on
            inventory attributes or outcomes, which guards against selection bias; a sample-ratio-mismatch check verifies the split. A production deployment would apply the
            same hash in the auction path.
          </div>
        </Card>
      </div>

      <Card title="3 · Experiments for this dataset" className="mt-4">
        {list.loading && !list.data && <Spinner />}
        {!experiments.length ? (
          <p className="text-sm text-ink2">No experiments yet. Configure one above, or start from a simulator recommendation.</p>
        ) : (
          <table className="w-full">
            <thead><tr><Th>Name</Th><Th>Segment</Th><Th right>Control → treatment</Th><Th right>Allocation</Th><Th>Status</Th><Th>Created</Th><Th /></tr></thead>
            <tbody>
              {experiments.map((e) => (
                <tr key={e.experiment_id} onClick={() => setSelectedId(e.experiment_id)} className={cx("cursor-pointer hover:bg-plane", selected?.experiment_id === e.experiment_id && "bg-info-bg/60")}>
                  <Td className="font-medium">{e.name}</Td>
                  <Td className="text-xs">{segmentText(e.config.filters)}</Td>
                  <Td right>{fmtMoney(e.config.baseline_floor, cur)} → {fmtMoney(e.config.treatment_floor, cur)}</Td>
                  <Td right>{fmtPct(e.config.treatment_allocation, 1)}</Td>
                  <Td><StatusBadge status={e.status} /></Td>
                  <Td className="text-xs">{fmtDateTime(e.created_at)}</Td>
                  <Td right><Button variant="secondary" onClick={(ev) => { ev.stopPropagation(); runSim(e); }} disabled={busy !== null}>{busy === e.experiment_id ? "Simulating…" : "Run simulation"}</Button></Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {selected?.simulated_result && <div className="mt-4"><SimResult e={selected} currency={cur} /></div>}
      {selected && !selected.simulated_result && (
        <div className="mt-4"><Notice tone="info">“{selected.name}” is configured but has not been simulated. Configuration ≠ results: run the simulation to see replayed arm outcomes.</Notice></div>
      )}

      <Card title="Observed experiments in this dataset" subtitle="Arms recorded in the data itself (experiment_id / floor_policy_id) — measured outcomes, not simulations." className="mt-4"
        actions={observed.data?.available ? <SourceBadge source={observed.data.data_source} kind="observed_experiment" /> : undefined}>
        {observed.loading && !observed.data && <Spinner />}
        {observed.data && !observed.data.available && <p className="text-sm text-ink2">{observed.data.reason}</p>}
        {observed.data?.experiments.map((x) => (
          <div key={x.experiment_id} className="mb-3">
            <div className="text-sm font-medium">{x.experiment_id} <span className="text-xs font-normal text-muted">· {fmtInt(x.auctions)} auctions · {x.period?.start} → {x.period?.end}</span></div>
            <table className="mt-1 w-full">
              <thead><tr><Th>Arm</Th><Th right>Auctions</Th><Th right>Median floor</Th><Th right>Fill</Th><Th right>Avg CPM</Th><Th right>RPM</Th><Th right>RPM vs control (95% CI)</Th></tr></thead>
              <tbody>
                {x.arms.map((a) => (
                  <tr key={a.arm}>
                    <Td>{a.arm}{a.is_control && <Badge>control</Badge>}</Td>
                    <Td right>{fmtInt(a.auctions)}</Td><Td right>{fmtMoney(a.median_floor, cur)}</Td><Td right>{fmtPct(a.fill_rate)}</Td>
                    <Td right>{fmtMoney(a.avg_winning_cpm, cur)}</Td><Td right>{fmtMoney(a.rpm, cur, 3)}</Td>
                    <Td right>{a.is_control ? "—" : `${fmtSignedPct(a.rpm_vs_control_pct)} (${fmtSignedPct(a.ci_low_pct)} … ${fmtSignedPct(a.ci_high_pct)})`}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-[11px] text-muted">{x.note}</p>
          </div>
        ))}
      </Card>
    </>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <div className="text-[11px] text-ink2">{label}</div>
      <div className="text-lg font-semibold tabular-nums">{value}</div>
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  if (status === "simulated_rolled_back") return <Badge tone="bad">✕ Simulated rollback</Badge>;
  if (status === "simulated") return <Badge tone="good">✓ Simulated</Badge>;
  return <Badge>Configured</Badge>;
}

function SimResult({ e, currency }: { e: Experiment; currency: string }) {
  const r = e.simulated_result!;
  const g = r.guardrails;
  const d = r.rpm_difference;
  const decline = e.config.rollback.max_revenue_decline_pct;
  return (
    <Card title={`Simulated result — ${e.name}`} subtitle={r.label} actions={<SourceBadge source={r.data_source} kind="simulated_experiment" />}>
      {g.rollback_triggered ? (
        <Notice tone="bad" title={`Guardrail breached on ${g.rollback_date}`}>{g.rollback_reason}. {g.action}</Notice>
      ) : (
        <Notice tone={g.action.startsWith("Guardrails were never") ? "warn" : "good"}>{g.action}</Notice>
      )}
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div>
          <table className="w-full">
            <thead><tr><Th>Arm</Th><Th right>Floor</Th><Th right>Auctions</Th><Th right>Fill</Th><Th right>Avg CPM</Th><Th right>RPM</Th></tr></thead>
            <tbody>
              {(["control", "treatment"] as const).map((k) => {
                const a = r.arms[k];
                return (
                  <tr key={k}>
                    <Td className="capitalize">{k}</Td><Td right>{fmtMoney(a.floor, currency)}</Td><Td right>{fmtInt(a.auctions)}</Td>
                    <Td right>{fmtPct(a.fill_rate)}</Td><Td right>{fmtMoney(a.avg_winning_cpm, currency)}</Td><Td right>{fmtMoney(a.rpm, currency, 3)}</Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="mt-3 space-y-1 text-sm">
            <div>
              <span className="text-ink2">RPM difference (treatment − control): </span>
              <strong>{fmtSignedPct(d.relative_pct)}</strong>
              <span className="text-ink2"> · 95% CI {fmtSignedPct(d.relative_ci_low_pct)} to {fmtSignedPct(d.relative_ci_high_pct)} · p = {d.p_value != null ? d.p_value.toPrecision(2) : "—"}</span>
            </div>
            <div className="text-xs text-muted">{d.test}. Sample sizes are shown per arm above.</div>
            <Notice tone={r.powered ? "info" : "warn"}>{r.conclusion}</Notice>
            <div className="text-xs text-ink2">
              Sample-ratio check: observed treatment share {fmtPct(r.srm.observed_allocation, 2)} vs configured {fmtPct(r.srm.configured_allocation, 1)} (p = {r.srm.p_value.toPrecision(2)}) —{" "}
              {r.srm.mismatch ? <strong className="text-bad-ink">✕ mismatch: assignment is suspect</strong> : <span className="text-good-ink">✓ consistent</span>}
            </div>
          </div>
        </div>
        <div>
          <div className="text-xs font-medium text-ink2">Cumulative treatment RPM vs control, by day (guardrail at −{decline}%)</div>
          {g.timeline.length > 0 ? (
            <TrendChart data={g.timeline} xKey="date" yKey="relative_rpm_delta_pct" name="Treatment vs control RPM" format={(v) => fmtSignedPct(v)}
              height={200} color={C.series1} refY={-decline} refLabel={`Rollback at −${decline}%`} />
          ) : <p className="text-sm text-ink2">No daily timeline (no timestamps).</p>}
        </div>
      </div>
      <ul className="mt-3 list-disc pl-4 text-xs text-ink2">{r.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
    </Card>
  );
}
