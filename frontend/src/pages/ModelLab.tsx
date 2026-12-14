import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import type { DatasetSummary, ModelRecord } from "../api/types";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  LevelBadge,
  Notice,
  PageHeader,
  Spinner,
  Td,
  Th,
  cx,
  inputCls,
} from "../components/ui";
import { C, axisProps, gridProps } from "../lib/chartTheme";
import { fmtDateTime, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSignedPct } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

const STATUS: Record<ModelRecord["status"], { label: string; tone: "good" | "warn" | "bad" | "neutral"; text: string }> = {
  trained: { label: "✓ Model trained", tone: "good", text: "Gradient-boosted trees and the statistical baseline were both fitted and compared on the validation period." },
  baseline_only: { label: "◐ Baseline only", tone: "warn", text: "Only the interpretable statistical baseline was fitted; there was not enough data for gradient-boosted trees." },
  insufficient_data: { label: "✕ Insufficient data", tone: "bad", text: "No model was produced. The data cannot support training — see the reasons." },
  failed: { label: "✕ Training failed", tone: "bad", text: "Training raised an error. No model was produced." },
};

export function ModelLabPage() {
  const { active } = useDatasets();
  const navigate = useNavigate();
  const id = active?.dataset_id;
  const summary = useAsync<DatasetSummary>(() => (id ? api.summary(id) : null), [id]);
  const models = useAsync<ModelRecord[]>(() => (id ? api.models(id) : null), [id]);
  const [params, setParams] = useState({ valid_fraction: 0.2, max_iter: 200, learning_rate: 0.08, max_leaf_nodes: 31, min_samples_leaf: 100, seed: 0 });
  const [training, setTraining] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (!active) {
    return (
      <>
        <PageHeader title="Model Lab" />
        <EmptyState title="Load a dataset first" action={<Button onClick={() => navigate("/data")}>Go to Auction Data</Button>} />
      </>
    );
  }

  const train = async () => {
    setTraining(true);
    setError(null);
    try {
      const rec = await api.train({ dataset_id: active.dataset_id, ...params });
      setSelectedId(rec.model_id);
      models.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTraining(false);
    }
  };

  const list = models.data ?? [];
  const selected = list.find((m) => m.model_id === selectedId) ?? list[0] ?? null;
  const cap = summary.data?.capabilities.find((c) => c.key === "model_training");
  const featureFields = ["auction_filled", "existing_floor_price", "event_timestamp", "clearing_price", "winning_bid_price", "bid_count",
    "publisher_id", "placement_id", "inventory_type", "device_type", "country"];
  const num = (k: keyof typeof params) => (e: React.ChangeEvent<HTMLInputElement>) => setParams({ ...params, [k]: Number(e.target.value) });

  return (
    <>
      <PageHeader
        title="Model Lab"
        subtitle="Train fill-probability and conditional-price models on this dataset with a chronological holdout. Every metric shown is computed on held-out data from the actual training run."
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Card title="Dataset & feature availability" subtitle={active.name}>
          {summary.loading && !summary.data && <Spinner />}
          {cap && (
            <div className="mb-3 flex items-start gap-2 text-sm">
              <LevelBadge level={cap.level} />
              <span className="text-ink2">{cap.detail}{cap.requires.length > 0 && ` Needs: ${cap.requires.join(", ")}.`}</span>
            </div>
          )}
          <table className="w-full">
            <thead><tr><Th>Field</Th><Th>Role</Th><Th>Available</Th></tr></thead>
            <tbody>
              {featureFields.map((f) => {
                const p = summary.data?.dataset.provenance.find((x) => x.field === f);
                const role = f === "auction_filled" ? "Fill target" : ["clearing_price", "winning_bid_price"].includes(f) ? "Price target" : f === "bid_count" ? "Participation target" : f === "event_timestamp" ? "Time features & split" : "Feature";
                return (
                  <tr key={f}>
                    <Td className="font-mono text-xs">{f}</Td>
                    <Td className="text-xs text-ink2">{role}</Td>
                    <Td>{!p || p.status === "absent" ? <Badge tone="bad">✕ absent</Badge> : <Badge tone={p.status === "observed" ? "good" : "warn"}>{p.status}</Badge>}</Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>

        <Card title="Train" subtitle="Validation: chronological holdout — the model is fitted on the earlier period and scored on the latest one.">
          <div className="grid grid-cols-3 gap-2">
            <Field label="Validation fraction" tip="Share of the most recent data held out for evaluation."><input type="number" className={inputCls} min={0.05} max={0.5} step={0.05} value={params.valid_fraction} onChange={num("valid_fraction")} /></Field>
            <Field label="Boosting iterations"><input type="number" className={inputCls} min={10} max={1000} value={params.max_iter} onChange={num("max_iter")} /></Field>
            <Field label="Learning rate"><input type="number" className={inputCls} min={0.01} max={1} step={0.01} value={params.learning_rate} onChange={num("learning_rate")} /></Field>
            <Field label="Max leaf nodes"><input type="number" className={inputCls} min={4} max={255} value={params.max_leaf_nodes} onChange={num("max_leaf_nodes")} /></Field>
            <Field label="Min samples / leaf"><input type="number" className={inputCls} min={5} value={params.min_samples_leaf} onChange={num("min_samples_leaf")} /></Field>
            <Field label="Seed"><input type="number" className={inputCls} min={0} value={params.seed} onChange={num("seed")} /></Field>
          </div>
          <div className="mt-3 flex items-center gap-3">
            <Button onClick={train} disabled={training}>{training ? "Training…" : "Train models"}</Button>
            <span className="text-xs text-muted">Fill: logistic regression vs gradient-boosted trees (monotone in floor). Price: per-placement median vs gradient-boosted trees.</span>
          </div>
          {training && <Spinner label="Training and evaluating on the holdout period…" />}
          {error && <div className="mt-3"><ErrorBanner message={error} /></div>}

          <div className="mt-4">
            <div className="mb-1 text-xs font-semibold text-ink">Training runs for this dataset</div>
            {models.error && <ErrorBanner message={models.error} onRetry={models.reload} />}
            {!list.length ? (
              <p className="text-sm text-ink2">No training runs yet. The simulator uses offline bid replay, which needs no model, whenever the data contains bids.</p>
            ) : (
              <table className="w-full">
                <thead><tr><Th>Version</Th><Th>Status</Th><Th>Trained</Th><Th>Selected fill model</Th><Th>Used by simulator</Th></tr></thead>
                <tbody>
                  {list.map((m) => (
                    <tr key={m.model_id} onClick={() => setSelectedId(m.model_id)} className={cx("cursor-pointer hover:bg-plane", selected?.model_id === m.model_id && "bg-info-bg/60")}>
                      <Td>{m.version > 0 ? `v${m.version}` : "—"}<div className="text-[11px] text-muted">{m.model_id}</div></Td>
                      <Td><Badge tone={STATUS[m.status].tone}>{STATUS[m.status].label}</Badge></Td>
                      <Td className="text-xs">{fmtDateTime(m.created_at)}</Td>
                      <Td className="text-xs">{m.fill_model?.selected ?? "—"}</Td>
                      <Td className="text-xs">{m.usable_for_simulation ? "Yes" : "No"}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Card>
      </div>
      {selected && <div className="mt-4"><ModelDetail m={selected} currency={active.currency} /></div>}
    </>
  );
}

function ModelDetail({ m, currency }: { m: ModelRecord; currency: string }) {
  const st = STATUS[m.status];
  if (m.status === "insufficient_data" || m.status === "failed") {
    return (
      <Card title={`Training run ${m.model_id}`}>
        <Notice tone="bad" title={st.label}>
          {st.text} {m.message}
          {m.reasons && <ul className="mt-1 list-disc pl-4">{m.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
        </Notice>
        <p className="mt-2 text-sm text-ink2">The rest of the product remains usable: the simulator falls back to offline replay when bids are available, or reports clearly that the analysis is not supported.</p>
      </Card>
    );
  }
  const fm = m.fill_model!;
  const v = m.validation!;
  return (
    <div className="space-y-4">
      <Card title={`Model v${m.version} — ${m.model_id}`} subtitle={`${st.text} Trained in ${m.training_seconds}s.`}
        actions={<Badge tone={st.tone}>{st.label}</Badge>}>
        <div className="grid gap-4 md:grid-cols-3">
          <div className="text-sm">
            <div className="text-xs font-semibold text-ink">Validation</div>
            <div className="mt-1 text-ink2">Strategy: <strong className="text-ink">{v.strategy}</strong></div>
            <div className="text-ink2">Train: {fmtInt(v.train_rows)} auctions{v.train_period && ` (${v.train_period[0]} → ${v.train_period[1]})`}</div>
            <div className="text-ink2">Validate: {fmtInt(v.valid_rows)} auctions{v.valid_period && ` (${v.valid_period[0]} → ${v.valid_period[1]})`}</div>
          </div>
          <div className="text-sm">
            <div className="text-xs font-semibold text-ink">Floor coverage</div>
            <div className="mt-1 text-ink2">{m.distinct_floors} distinct floors; p2–p98 {fmtNum(m.floor_range?.[0])}–{fmtNum(m.floor_range?.[1])}</div>
            <div className="text-ink2">{m.usable_for_simulation ? "Usable for floor simulation within this range." : "Not usable for floor simulation."}</div>
          </div>
          <div className="text-sm">
            <div className="text-xs font-semibold text-ink">Data source</div>
            <div className="mt-1 text-ink2">{m.dataset_name} ({m.data_source})</div>
          </div>
        </div>
        {(m.warnings ?? []).map((w) => <div key={w} className="mt-2"><Notice tone="warn">{w}</Notice></div>)}
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Fill-probability model" subtitle={`Target: auction_filled. Selected: ${fm.selected} (lowest validation log loss). Reference = always predicting the training fill rate.`}>
          <table className="w-full">
            <thead><tr><Th>Model</Th><Th right tip="Lower is better.">Log loss</Th><Th right tip="Mean squared error of probabilities. Lower is better.">Brier</Th><Th right>AUC</Th><Th right>n</Th></tr></thead>
            <tbody>
              {Object.entries(fm.families).map(([k, x]) => (
                <tr key={k} className={k === fm.selected ? "font-medium" : ""}>
                  <Td>{k === "gbdt" ? "Gradient-boosted trees" : "Logistic regression (baseline)"}{k === fm.selected && " ✓"}</Td>
                  <Td right>{fmtNum(x.log_loss, 4)}</Td><Td right>{fmtNum(x.brier, 4)}</Td><Td right>{fmtNum(x.auc, 3)}</Td><Td right>{fmtInt(x.n)}</Td>
                </tr>
              ))}
              {(() => { const any = Object.values(fm.families)[0]; return (
                <tr className="text-ink2"><Td>Reference (base rate {fmtPct(any.positive_rate)})</Td><Td right>{fmtNum(any.reference_log_loss, 4)}</Td><Td right>{fmtNum(any.reference_brier, 4)}</Td><Td right>0.500</Td><Td right /></tr>
              ); })()}
            </tbody>
          </table>
          <div className="mt-3 text-xs font-medium text-ink2">Calibration on the validation period (expected calibration error {fmtNum(fm.ece, 3)})</div>
          <div style={{ height: 220 }} role="img" aria-label="Calibration diagram">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={fm.calibration} margin={{ top: 8, right: 12, bottom: 12, left: 0 }}>
                <CartesianGrid {...gridProps} vertical />
                <XAxis dataKey="mean_predicted" type="number" domain={[0, 1]} {...axisProps} tickFormatter={(x: number) => fmtPct(x, 0)}
                  label={{ value: "Mean predicted fill probability", position: "insideBottom", offset: -6, fill: C.axis, fontSize: 11 }} />
                <YAxis type="number" domain={[0, 1]} {...axisProps} width={44} tickFormatter={(x: number) => fmtPct(x, 0)} />
                <Tooltip content={({ active, payload }) => {
                  const p = payload?.[0]?.payload as (typeof fm.calibration)[number] | undefined;
                  if (!active || !p) return null;
                  return <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-md">Bin {p.bin}: predicted {fmtPct(p.mean_predicted)}, observed {fmtPct(p.observed_rate)} (n={fmtInt(p.n)})</div>;
                }} />
                <Line data={[{ mean_predicted: 0, observed_rate: 0 }, { mean_predicted: 1, observed_rate: 1 }]} dataKey="observed_rate" stroke={C.baseline} strokeWidth={1} dot={false} isAnimationActive={false} />
                <Scatter dataKey="observed_rate" fill={C.series1} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className="text-[11px] text-muted">Points on the grey diagonal are perfectly calibrated.</p>
        </Card>

        <div className="space-y-4">
          {m.price_model && (
            <Card title="Conditional price model" subtitle={`Target: ${m.price_model.target} given a fill, ${m.price_model.unit}. Selected: ${m.price_model.selected}.`}>
              <table className="w-full">
                <thead><tr><Th>Model</Th><Th right>MAE</Th><Th right>Median AE</Th><Th right>Mean actual</Th><Th right>Mean predicted</Th></tr></thead>
                <tbody>
                  {Object.entries(m.price_model.families).map(([k, x]) => (
                    <tr key={k} className={k === m.price_model!.selected ? "font-medium" : ""}>
                      <Td>{k === "gbdt" ? "Gradient-boosted trees" : "Per-placement median (baseline)"}{k === m.price_model!.selected && " ✓"}</Td>
                      <Td right>{fmtMoney(x.mae, currency, 3)}</Td><Td right>{fmtMoney(x.median_ae, currency, 3)}</Td>
                      <Td right>{fmtMoney(x.mean_actual, currency, 3)}</Td><Td right>{fmtMoney(x.mean_predicted, currency, 3)}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
          {m.revenue_check && (
            <Card title="Revenue-oriented check" subtitle={m.revenue_check.note}>
              <div className="flex gap-6 text-sm">
                <div><div className="text-xs text-ink2">Observed RPM</div><div className="text-lg font-semibold">{fmtMoney(m.revenue_check.observed_rpm, currency, 3)}</div></div>
                <div><div className="text-xs text-ink2">Predicted RPM</div><div className="text-lg font-semibold">{fmtMoney(m.revenue_check.predicted_rpm, currency, 3)}</div></div>
                <div><div className="text-xs text-ink2">Relative error</div><div className="text-lg font-semibold">{fmtSignedPct(m.revenue_check.relative_error != null ? m.revenue_check.relative_error * 100 : null)}</div></div>
              </div>
              {m.revenue_check.relative_error != null && Math.abs(m.revenue_check.relative_error) > 0.1 && (
                <div className="mt-2"><Notice tone="warn">Predicted RPM differs from observed by more than 10% on the validation period. This often indicates drift between the training and validation periods (e.g. a demand change); treat model-based simulations with caution.</Notice></div>
              )}
            </Card>
          )}
          {m.bid_model && (
            <Card title="Bid participation model" subtitle={m.bid_model.note}>
              <p className="text-sm text-ink2">MAE {fmtNum(m.bid_model.metrics.mae, 2)} bids vs {fmtNum(m.bid_model.metrics.reference_mae, 2)} for the training mean.</p>
            </Card>
          )}
          <Card title="Features used">
            <table className="w-full">
              <tbody>
                {Object.entries(m.features?.descriptions ?? {}).map(([k, d]) => (
                  <tr key={k}><Td className="font-mono text-xs">{k}</Td><Td className="text-xs text-ink2">{d}</Td></tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      </div>

      {m.segment_evaluation && m.segment_evaluation.length > 0 && (
        <Card title={`Segment-level evaluation (by ${m.segment_by})`} subtitle="Validation period. Small segments have noisy metrics.">
          <div className="max-h-[360px] overflow-auto">
            <table className="w-full">
              <thead className="sticky top-0 bg-surface"><tr><Th>Segment</Th><Th right>n</Th><Th right>Observed fill</Th><Th right>Predicted fill</Th><Th right>Log loss</Th><Th right>Observed RPM</Th><Th right>Predicted RPM</Th></tr></thead>
              <tbody>
                {m.segment_evaluation.map((s) => (
                  <tr key={s.segment}>
                    <Td>{s.segment}</Td><Td right>{fmtInt(s.n)}</Td><Td right>{fmtPct(s.observed_fill)}</Td><Td right>{fmtPct(s.predicted_fill)}</Td>
                    <Td right>{fmtNum(s.log_loss, 3)}</Td><Td right>{fmtMoney(s.observed_rpm, currency, 3)}</Td><Td right>{fmtMoney(s.predicted_rpm, currency, 3)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card title="Limitations">
        <ul className="list-disc space-y-1 pl-4 text-sm text-ink2">{(m.limitations ?? []).map((l) => <li key={l}>{l}</li>)}</ul>
      </Card>
    </div>
  );
}
