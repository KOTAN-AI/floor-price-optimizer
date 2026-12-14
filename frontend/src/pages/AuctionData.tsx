import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { DatasetSummary, ImportRequest, UploadInspection, ValidationReport } from "../api/types";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  InfoTip,
  LevelBadge,
  Notice,
  PageHeader,
  Spinner,
  Td,
  Th,
  cx,
  inputCls,
} from "../components/ui";
import { fmtDate, fmtDateTime, fmtInt } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";
import { useLoadSynthetic } from "./Overview";

const GRANULARITY_HELP: Record<string, string> = {
  bid: "Bid-level: one row per bid; rows of the same auction share an event_id. The richest format — supports the full bid landscape and exact offline replay of any floor.",
  auction: "Auction-level: one row per auction opportunity, with its outcome and (ideally) the top bids. Supports replay when highest and second-highest bids are present.",
  aggregate: "Aggregated: one row per period × segment with opportunity, impression and revenue totals (e.g. ad-server reports). Supports descriptive metrics only — no per-auction replay or model training.",
};

export function AuctionDataPage() {
  const { datasets, active, setActive, refresh } = useDatasets();
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const remove = async (id: string) => {
    if (!window.confirm("Delete this dataset and its models, experiments and policies?")) return;
    setDeleting(id);
    try {
      await api.deleteDataset(id);
      const list = await refresh();
      if (active?.dataset_id === id) setActive(list[0]?.dataset_id ?? null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Auction Data"
        subtitle="Load the demo dataset or upload your own auction logs. Every upload is mapped to a canonical schema, validated, and checked for which analyses it can support."
      />
      <div className="space-y-4">
        {error && <ErrorBanner message={error} />}
        <Card title="Datasets" subtitle="Datasets are isolated: analyses always run on exactly one dataset, never a mix.">
          {datasets.length === 0 ? (
            <p className="text-sm text-ink2">No datasets yet. Generate the demo dataset or upload a CSV below.</p>
          ) : (
            <table className="w-full">
              <thead>
                <tr>
                  <Th>Name</Th><Th>Source</Th><Th>Granularity</Th><Th right>Auctions</Th><Th>Period</Th><Th>Created</Th><Th />
                </tr>
              </thead>
              <tbody>
                {datasets.map((d) => (
                  <tr key={d.dataset_id} className={d.dataset_id === active?.dataset_id ? "bg-info-bg/50" : ""}>
                    <Td>
                      <div className="font-medium">{d.name}</div>
                      <div className="text-[11px] text-muted">{d.dataset_id}</div>
                    </Td>
                    <Td>{d.source_kind === "synthetic" ? <Badge tone="warn">◆ Demo data</Badge> : <Badge tone="info">● Uploaded</Badge>}</Td>
                    <Td>{d.source_granularity}{d.source_granularity !== d.stored_granularity && ` → ${d.stored_granularity}`}</Td>
                    <Td right>{fmtInt(d.row_count)}</Td>
                    <Td>{d.time_start ? `${fmtDate(d.time_start)} – ${fmtDate(d.time_end)}` : "—"}</Td>
                    <Td>{fmtDateTime(d.created_at)}</Td>
                    <Td right>
                      <div className="flex justify-end gap-1">
                        {d.dataset_id === active?.dataset_id ? (
                          <Badge tone="navy">Active</Badge>
                        ) : (
                          <Button variant="secondary" onClick={() => setActive(d.dataset_id)}>Set active</Button>
                        )}
                        <Button variant="ghost" onClick={() => remove(d.dataset_id)} disabled={deleting === d.dataset_id}>
                          Delete
                        </Button>
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
          <SyntheticCard />
          <UploadWizard />
        </div>

        {active && <DatasetDetail datasetId={active.dataset_id} />}
      </div>
    </>
  );
}

function SyntheticCard() {
  const synth = useLoadSynthetic();
  const [p, setP] = useState({
    n_events: 120000, n_days: 28, seed: 7, n_publishers: 3, auction_type: "second_price",
    floor_multiplier: 1.0, bidder_participation: 1.0, bid_dispersion: 1.0, demand_regimes: true, floor_test_share: 0.12,
  });
  const num = (k: keyof typeof p) => (e: React.ChangeEvent<HTMLInputElement>) => setP({ ...p, [k]: Number(e.target.value) });
  return (
    <Card title="Demo dataset" subtitle="Reproducible (fixed seed). Bids are generated first; outcomes are derived from them under the declared auction rules.">
      <Notice tone="warn">Demo data — generated for illustration, not customer observations.</Notice>
      <div className="mt-3 grid grid-cols-2 gap-3">
        <Field label="Auction opportunities"><input type="number" className={inputCls} value={p.n_events} min={1000} max={1000000} step={10000} onChange={num("n_events")} /></Field>
        <Field label="Days"><input type="number" className={inputCls} value={p.n_days} min={7} max={120} onChange={num("n_days")} /></Field>
        <Field label="Random seed"><input type="number" className={inputCls} value={p.seed} min={0} onChange={num("seed")} /></Field>
        <Field label="Publishers"><input type="number" className={inputCls} value={p.n_publishers} min={1} max={3} onChange={num("n_publishers")} /></Field>
        <Field label="Auction type">
          <select className={inputCls} value={p.auction_type} onChange={(e) => setP({ ...p, auction_type: e.target.value })}>
            <option value="second_price">Second-price</option>
            <option value="first_price">First-price</option>
          </select>
        </Field>
        <Field label="Floor multiplier" tip="Scales every existing floor. >1 makes current floors more restrictive.">
          <input type="number" className={inputCls} value={p.floor_multiplier} min={0.1} max={5} step={0.1} onChange={num("floor_multiplier")} />
        </Field>
        <Field label="Bidder participation" tip="Scales the expected number of bidders per auction.">
          <input type="number" className={inputCls} value={p.bidder_participation} min={0.1} max={5} step={0.1} onChange={num("bidder_participation")} />
        </Field>
        <Field label="Bid dispersion" tip="Scales the log-normal spread of individual bids around the impression's value.">
          <input type="number" className={inputCls} value={p.bid_dispersion} min={0.1} max={5} step={0.1} onChange={num("bid_dispersion")} />
        </Field>
        <Field label="Randomised floor-test share" tip="Share of traffic in a labelled floor test (control / −25% / +25%). Provides clean floor variation for models and an observed experiment.">
          <input type="number" className={inputCls} value={p.floor_test_share} min={0} max={0.5} step={0.01} onChange={num("floor_test_share")} />
        </Field>
        <label className="mt-5 flex items-center gap-2 text-sm text-ink2">
          <input type="checkbox" checked={p.demand_regimes} onChange={(e) => setP({ ...p, demand_regimes: e.target.checked })} />
          Demand regimes (soft week, period-end push)
        </label>
      </div>
      <div className="mt-4 flex items-center gap-3">
        <Button onClick={() => synth.load(p)} disabled={synth.busy}>
          {synth.busy ? "Generating…" : "Generate and load"}
        </Button>
        <span className="text-xs text-muted">Defaults reproduce the demo script exactly.</span>
      </div>
      {synth.error && <div className="mt-3"><ErrorBanner message={synth.error} /></div>}
    </Card>
  );
}

function UploadWizard() {
  const { refresh, setActive, active } = useDatasets();
  const [file, setFile] = useState<File | null>(null);
  const [insp, setInsp] = useState<UploadInspection | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [opts, setOpts] = useState({
    granularity: "auction", price_unit: "cpm", revenue_unit: "currency", auction_type: "unknown",
    currency: "USD", timezone: "UTC", derive_revenue_from_price: false, drop_invalid_rows: false, name: "",
  });
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const reset = () => {
    setFile(null); setInsp(null); setMapping({}); setReport(null); setError(null);
  };

  const upload = async () => {
    if (!file) return;
    setBusy("upload"); setError(null); setReport(null); setDone(null);
    try {
      const r = await api.upload(file);
      setInsp(r);
      setMapping(r.suggested_mapping);
      setOpts((o) => ({ ...o, granularity: r.suggested_granularity, ...r.suggested_options, name: file.name.replace(/\.[^.]+$/, "") }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const body = (): ImportRequest => ({ upload_id: insp!.upload_id, mapping, ...opts, name: opts.name || undefined });

  const validate = async () => {
    setBusy("validate"); setError(null);
    try { setReport(await api.validate(body())); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  const doImport = async () => {
    setBusy("import"); setError(null);
    try {
      const r = await api.importDataset(body());
      await refresh();
      setActive(r.dataset.dataset_id);
      setDone(`Imported ${fmtInt(r.dataset.row_count)} rows as "${r.dataset.name}". It is now the active dataset.`);
      reset();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const fields = useMemo(
    () => (insp?.canonical_fields ?? []).filter((f) => f.granularities.includes(opts.granularity)),
    [insp, opts.granularity],
  );

  return (
    <Card title="Upload historical auction data" subtitle="CSV, TSV or TXT up to 50 MB. Raw rows are not logged. Nothing is imported until validation passes.">
      {done && <div className="mb-3"><Notice tone="good">{done}</Notice></div>}
      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label="CSV file"
          type="file"
          accept=".csv,.tsv,.txt,text/csv"
          className="text-sm file:mr-3 file:rounded-md file:border file:border-line file:bg-white file:px-3 file:py-1.5 file:text-sm"
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); setInsp(null); setReport(null); }}
        />
        <Button onClick={upload} disabled={!file || busy !== null}>{busy === "upload" ? "Reading…" : "Inspect file"}</Button>
        {insp && <Button variant="ghost" onClick={reset}>Start over</Button>}
      </div>
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
      {!insp && !error && (
        <p className="mt-3 text-xs text-muted">
          Expected: a header row and one record per row.
          {active?.source_kind === "synthetic" && " Uploading does not modify the demo dataset."}
        </p>
      )}

      {insp && (
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap gap-2 text-xs text-ink2">
            <Badge>{insp.filename}</Badge>
            <Badge>{fmtInt(insp.rows)} rows</Badge>
            <Badge>{insp.columns.length} columns</Badge>
            <Badge>delimiter: {insp.delimiter}</Badge>
            {insp.detected_format !== "generic" && <Badge tone="info">Detected: {insp.detected_format.replace("_", " ")}</Badge>}
          </div>
          {insp.format_notes.length > 0 && (
            <Notice tone="warn" title="About this format">
              <ul className="list-disc pl-4">{insp.format_notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </Notice>
          )}

          <details open className="rounded-md border border-line">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium">Column profile &amp; preview</summary>
            <div className="overflow-x-auto px-3 pb-3">
              <table className="w-full">
                <thead><tr><Th>Column</Th><Th>Detected type</Th><Th right>Missing</Th><Th right>Distinct</Th><Th>Sample values</Th></tr></thead>
                <tbody>
                  {insp.columns.map((c) => (
                    <tr key={c.name}>
                      <Td className="font-mono text-xs">{c.name}</Td>
                      <Td>{c.inferred_type}</Td>
                      <Td right className={c.missing_pct > 20 ? "text-warn-ink" : ""}>{c.missing_pct.toFixed(1)}%</Td>
                      <Td right>{fmtInt(c.unique_count)}</Td>
                      <Td className="max-w-xs truncate font-mono text-xs text-ink2">{c.sample_values.join(", ")}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-xs">
                  <thead><tr>{insp.columns.map((c) => <Th key={c.name}>{c.name}</Th>)}</tr></thead>
                  <tbody>
                    {insp.preview.map((row, i) => (
                      <tr key={i}>{insp.columns.map((c) => <Td key={c.name} className="whitespace-nowrap font-mono text-xs">{row[c.name] ?? <span className="text-muted">∅</span>}</Td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>

          <div>
            <h3 className="text-sm font-semibold">1 · What does one row represent?</h3>
            <div className="mt-2 grid gap-2 md:grid-cols-3">
              {(["bid", "auction", "aggregate"] as const).map((g) => (
                <label key={g} className={cx("cursor-pointer rounded-md border px-3 py-2 text-xs", opts.granularity === g ? "border-navy bg-info-bg/60" : "border-line")}>
                  <input type="radio" name="granularity" className="mr-1.5" checked={opts.granularity === g}
                    onChange={() => { setOpts({ ...opts, granularity: g }); setReport(null); }} />
                  <span className="font-semibold capitalize">{g === "aggregate" ? "Aggregated" : `${g}-level`}</span>
                  <p className="mt-1 text-ink2">{GRANULARITY_HELP[g]}</p>
                </label>
              ))}
            </div>
          </div>

          <div>
            <h3 className="text-sm font-semibold">2 · Map columns to canonical fields</h3>
            <p className="text-xs text-muted">Leave a field unmapped if your data does not contain it. Nothing is filled in for unmapped fields.</p>
            <div className="mt-2 grid gap-x-4 gap-y-2 md:grid-cols-2">
              {fields.map((f) => (
                <div key={f.name} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-center gap-2">
                  <span className="flex items-center text-xs">
                    <code className="text-ink">{f.name}</code>
                    <InfoTip text={`${f.description}${f.is_price ? " Price field: converted to CPM using the declared unit." : ""}`} />
                  </span>
                  <select aria-label={`Source column for ${f.name}`} className={cx(inputCls, "py-1 text-xs")}
                    value={mapping[f.name] ?? ""}
                    onChange={(e) => { setMapping({ ...mapping, [f.name]: e.target.value }); setReport(null); }}>
                    <option value="">— not mapped —</option>
                    {insp.columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                  </select>
                </div>
              ))}
            </div>
          </div>

          <div>
            <h3 className="text-sm font-semibold">3 · Declare units and auction rules</h3>
            <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-3">
              <Field label="Price unit" tip="How floors, bids and clearing prices are expressed in the file. All prices are converted to CPM.">
                <select className={inputCls} value={opts.price_unit} onChange={(e) => { setOpts({ ...opts, price_unit: e.target.value }); setReport(null); }}>
                  <option value="cpm">CPM (per 1,000 impressions)</option>
                  <option value="per_impression">Per impression</option>
                  <option value="cpm_micros">CPM × 1,000,000 (micros)</option>
                  <option value="cpm_minor">CPM in minor units (cents, fen)</option>
                </select>
              </Field>
              <Field label="Revenue unit">
                <select className={inputCls} value={opts.revenue_unit} onChange={(e) => { setOpts({ ...opts, revenue_unit: e.target.value }); setReport(null); }}>
                  <option value="currency">Currency (major units)</option>
                  <option value="minor">Minor units (cents)</option>
                  <option value="micros">Micros</option>
                </select>
              </Field>
              <Field label="Auction type" tip="Determines the price an auction clears at under a different floor. 'Unknown' disables floor replay.">
                <select className={inputCls} value={opts.auction_type} onChange={(e) => { setOpts({ ...opts, auction_type: e.target.value }); setReport(null); }}>
                  <option value="unknown">Unknown</option>
                  <option value="first_price">First-price</option>
                  <option value="second_price">Second-price</option>
                </select>
              </Field>
              <Field label="Currency (if no column)"><input className={inputCls} maxLength={3} value={opts.currency} onChange={(e) => setOpts({ ...opts, currency: e.target.value.toUpperCase() })} /></Field>
              <Field label="Timezone of naive timestamps" hint="Stored as UTC"><input className={inputCls} value={opts.timezone} onChange={(e) => setOpts({ ...opts, timezone: e.target.value })} /></Field>
              <Field label="Dataset name"><input className={inputCls} value={opts.name} onChange={(e) => setOpts({ ...opts, name: e.target.value })} /></Field>
            </div>
            <div className="mt-2 flex flex-wrap gap-4 text-xs text-ink2">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={opts.derive_revenue_from_price} onChange={(e) => { setOpts({ ...opts, derive_revenue_from_price: e.target.checked }); setReport(null); }} />
                Derive revenue from clearing price (only if no revenue column; I confirm the price unit and meaning)
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={opts.drop_invalid_rows} onChange={(e) => { setOpts({ ...opts, drop_invalid_rows: e.target.checked }); setReport(null); }} />
                Drop invalid rows instead of failing
              </label>
            </div>
          </div>

          <div className="flex gap-2">
            <Button variant="secondary" onClick={validate} disabled={busy !== null}>{busy === "validate" ? "Validating…" : "Validate"}</Button>
            <Button onClick={doImport} disabled={busy !== null || !report?.ok}>{busy === "import" ? "Importing…" : "Import dataset"}</Button>
          </div>
          {report && <ValidationView report={report} />}
        </div>
      )}
    </Card>
  );
}

function ValidationView({ report }: { report: ValidationReport }) {
  return (
    <div className="space-y-2">
      <Notice tone={report.ok ? "good" : "bad"} title={report.ok ? "Validation passed" : "Validation failed — nothing can be imported yet"}>
        {fmtInt(report.input_rows)} rows read · {fmtInt(report.valid_rows)} valid
        {report.dropped_rows > 0 && ` · ${fmtInt(report.dropped_rows)} dropped`}
        {report.ok && ` · stored as ${report.stored_granularity}-level · prices in ${report.currency} CPM`}
      </Notice>
      {[...report.errors.map((i) => ({ ...i, t: "bad" as const })), ...report.warnings.map((i) => ({ ...i, t: "warn" as const })), ...report.info.map((i) => ({ ...i, t: "info" as const }))].map((i, k) => (
        <Notice key={k} tone={i.t}>
          <span className="font-mono text-[11px] opacity-70">{i.code}</span> {i.message}
          {i.examples.length > 0 && <span className="block text-xs opacity-80">e.g. {i.examples.join("; ")}</span>}
        </Notice>
      ))}
      {report.capabilities.length > 0 && <CapabilityTable caps={report.capabilities} />}
    </div>
  );
}

function CapabilityTable({ caps }: { caps: ValidationReport["capabilities"] }) {
  return (
    <table className="w-full">
      <thead><tr><Th>Analysis</Th><Th>Status</Th><Th>Why</Th><Th>Would need</Th></tr></thead>
      <tbody>
        {caps.map((c) => (
          <tr key={c.key}>
            <Td className="font-medium">{c.label}</Td>
            <Td><LevelBadge level={c.level} /></Td>
            <Td className="text-xs text-ink2">{c.detail}</Td>
            <Td className="text-xs text-muted">{c.requires.join(", ")}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function DatasetDetail({ datasetId }: { datasetId: string }) {
  const s = useAsync<DatasetSummary>(() => api.summary(datasetId), [datasetId]);
  if (s.loading && !s.data) return <Spinner />;
  if (s.error) return <ErrorBanner message={s.error} onRetry={s.reload} />;
  if (!s.data) return <EmptyState title="No dataset selected" />;
  const { dataset: d, capabilities, preview, missing } = s.data;
  const cols = preview.length ? Object.keys(preview[0]) : [];
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title={`Data capabilities — ${d.name}`} subtitle="Which analyses this dataset can support, and what would unlock the rest.">
        <CapabilityTable caps={capabilities} />
      </Card>
      <Card title="Field provenance" subtitle="Every canonical field is observed, derived by a stated rule, or absent. Absent fields are never invented.">
        <table className="w-full">
          <thead><tr><Th>Field</Th><Th>Status</Th><Th>Source / rule</Th><Th right>Missing</Th></tr></thead>
          <tbody>
            {d.provenance.map((p) => (
              <tr key={p.field}>
                <Td className="font-mono text-xs">{p.field}</Td>
                <Td>{p.status === "observed" ? <Badge tone="good">observed</Badge> : p.status === "derived" ? <Badge tone="warn">derived</Badge> : <Badge>absent</Badge>}</Td>
                <Td className="text-xs text-ink2">{p.rule ?? p.source_column ?? "—"}</Td>
                <Td right className="text-xs">{p.status === "absent" ? "—" : fmtInt(missing[p.field] ?? 0)}</Td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-muted">
          {d.timezone_note} Auction type: {d.auction_type.replace("_", "-")}. Price basis for CPM: {d.price_basis.replace(/_/g, " ")}.
          {s.data.bid_rows != null && ` Bid table: ${fmtInt(s.data.bid_rows)} bids.`}
        </p>
      </Card>
      {d.import_warnings.length > 0 && (
        <div className="xl:col-span-2">
          <Notice tone="warn" title="Notes recorded at import">
            <ul className="list-disc pl-4">{d.import_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          </Notice>
        </div>
      )}
      <Card title="Preview (first 10 canonical rows)" className="xl:col-span-2">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr>{cols.map((c) => <Th key={c}>{c}</Th>)}</tr></thead>
            <tbody>
              {preview.map((r, i) => (
                <tr key={i}>{cols.map((c) => <Td key={c} className="whitespace-nowrap font-mono text-xs">{r[c] == null ? <span className="text-muted">∅</span> : String(r[c])}</Td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
