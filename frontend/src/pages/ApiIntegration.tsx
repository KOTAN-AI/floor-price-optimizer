import { useState } from "react";
import { api } from "../api/client";
import type { Decision, Health, Policy } from "../api/types";
import { Badge, Button, Card, ErrorBanner, Field, Notice, PageHeader, Spinner, Td, Th, inputCls } from "../components/ui";
import { fmtMoney, fmtNum, segmentText } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useDatasets } from "../state/DatasetContext";

const METHOD_TONE: Record<string, "good" | "info" | "warn" | "bad"> = { get: "info", post: "good", delete: "bad", put: "warn" };

const REQUIREMENTS = [
  { need: "Descriptive metrics (fill, CPM, RPM)", fields: "event_timestamp, auction_filled, clearing_price or revenue, inventory dimensions", source: "SSP / ad-server auction logs" },
  { need: "Offline floor replay", fields: "Per-auction bids (bid-level rows) or highest + second-highest bid, existing floor, declared auction type", source: "SSP bid logs incl. losing bids" },
  { need: "Fill & price model training", fields: "auction_filled, existing_floor_price with meaningful variation, event_timestamp", source: "Auction logs; ideally a randomised floor test" },
  { need: "Experiment analysis", fields: "experiment_id, floor_policy_id per auction", source: "Assignment logged in the auction path" },
  { need: "Serving decisions", fields: "Auction context at request time (placement, geo, device…), current floor as fallback", source: "Prebid Server module / SSP floor service" },
];

export function ApiPage() {
  const { active } = useDatasets();
  const health = useAsync<Health>(() => api.health(), []);
  const spec = useAsync(() => api.openapi(), []);
  const policies = useAsync<Policy[]>(() => api.policies(), []);

  const [ctx, setCtx] = useState({ placement_id: "nw-article-native", country: "US", device_type: "mobile" });
  const [defaultFloor, setDefaultFloor] = useState("1.50");
  const [decision, setDecision] = useState<Decision | null>(null);
  const [bench, setBench] = useState<{ n: number; clientP50: number; clientP95: number; serverP50: number; serverP95: number } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const context = () => Object.fromEntries(Object.entries(ctx).filter(([, v]) => v.trim() !== ""));

  const decide = async () => {
    setBusy("decide"); setError(null);
    try { setDecision(await api.decide(context(), Number(defaultFloor))); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  const benchmark = async () => {
    setBusy("bench"); setError(null);
    const client: number[] = [];
    const server: number[] = [];
    try {
      for (let i = 0; i < 200; i++) {
        const t0 = performance.now();
        const d = await api.decide(context(), Number(defaultFloor));
        client.push(performance.now() - t0);
        server.push(d.server_latency_ms);
      }
      const q = (xs: number[], p: number) => [...xs].sort((a, b) => a - b)[Math.min(xs.length - 1, Math.floor(p * xs.length))];
      setBench({ n: client.length, clientP50: q(client, 0.5), clientP95: q(client, 0.95), serverP50: q(server, 0.5), serverP95: q(server, 0.95) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const setStatus = async (p: Policy, status: Policy["status"]) => {
    try { await api.setPolicyStatus(p.policy_id, status); policies.reload(); } catch (e) { setError((e as Error).message); }
  };

  const paths = Object.entries(spec.data?.paths ?? {}).flatMap(([path, ops]) =>
    Object.entries(ops).map(([method, op]) => ({ path, method, summary: op.summary ?? "", tag: op.tags?.[0] ?? "" })));

  return (
    <>
      <PageHeader
        title="API & Integration"
        subtitle="Everything in this demo is served by a documented REST API. Publishers and SSPs bring their auction data and objectives; the platform provides the data pipeline, optimisation, experimentation and decision serving."
        actions={<a className="text-sm font-medium text-navy underline" href="/docs" target="_blank" rel="noreferrer">Open interactive API docs ↗</a>}
      />
      {error && <div className="mb-3"><ErrorBanner message={error} /></div>}
      <div className="space-y-4">
        {health.data && (
          <Notice tone={health.data.demo_mode ? "warn" : "info"} title={`API ${health.data.status} · v${health.data.version}`}>
            Authentication: {health.data.authentication}. Tenants are resolved from the X-API-Key header, never from a client-supplied tenant id.
          </Notice>
        )}
        {health.error && <ErrorBanner message={health.error} onRetry={health.reload} />}

        <div className="grid gap-4 xl:grid-cols-2">
          <Card title="Floor decision endpoint" subtitle="POST /api/v1/decisions/floor — returns the floor of the most specific active policy matching the context, or your default floor.">
            <div className="grid grid-cols-2 gap-2">
              {(Object.keys(ctx) as (keyof typeof ctx)[]).map((k) => (
                <Field key={k} label={k}><input aria-label={k} className={inputCls} value={ctx[k]} onChange={(e) => setCtx({ ...ctx, [k]: e.target.value })} /></Field>
              ))}
              <Field label="default_floor (fallback)"><input aria-label="default floor" type="number" step="0.05" className={inputCls} value={defaultFloor} onChange={(e) => setDefaultFloor(e.target.value)} /></Field>
            </div>
            <div className="mt-3 flex gap-2">
              <Button onClick={decide} disabled={busy !== null}>Request decision</Button>
              <Button variant="secondary" onClick={benchmark} disabled={busy !== null}>{busy === "bench" ? "Measuring…" : "Measure latency (200 calls)"}</Button>
            </div>
            {decision && (
              <pre className="mt-3 whitespace-pre-wrap break-all rounded-md bg-navy p-3 text-xs text-white">{JSON.stringify(decision, null, 2)}</pre>
            )}
            {bench && (
              <div className="mt-3 text-sm">
                <table className="w-full">
                  <thead><tr><Th>Measured over {bench.n} sequential calls</Th><Th right>p50</Th><Th right>p95</Th></tr></thead>
                  <tbody>
                    <tr><Td>Server-side decision time</Td><Td right>{fmtNum(bench.serverP50, 3)} ms</Td><Td right>{fmtNum(bench.serverP95, 3)} ms</Td></tr>
                    <tr><Td>Browser round trip (incl. HTTP, dev proxy)</Td><Td right>{fmtNum(bench.clientP50, 1)} ms</Td><Td right>{fmtNum(bench.clientP95, 1)} ms</Td></tr>
                  </tbody>
                </table>
                <p className="mt-1 text-xs text-muted">Measured on this machine against the local dev server. This is not a production latency or throughput claim.</p>
              </div>
            )}
            <p className="mt-3 text-xs text-ink2">
              Safety: lookups run against an in-memory table; if a lookup exceeds the configured budget (default 25 ms) or no active policy matches, the caller's default floor is
              returned with <code>source</code> set to <code>fallback_timeout</code> or <code>fallback_default</code>. Callers should also apply their own client-side timeout.
            </p>
          </Card>

          <Card title="Floor policies" subtitle="Saved from the simulator. Activating a policy only affects this demo's decision endpoint — no external auction system is changed.">
            {policies.loading && !policies.data && <Spinner />}
            {!policies.data?.length ? (
              <p className="text-sm text-ink2">No policies yet. Save one from a Floor Simulator recommendation.</p>
            ) : (
              <table className="w-full">
                <thead><tr><Th>Policy</Th><Th right>Floor</Th><Th>Status</Th><Th /></tr></thead>
                <tbody>
                  {policies.data.map((p) => (
                    <tr key={p.policy_id}>
                      <Td>
                        <div className="text-sm font-medium">{segmentText(p.segment)}</div>
                        <div className="text-[11px] text-muted">{p.policy_id}{active && p.dataset_id !== active.dataset_id ? " · other dataset" : ""}</div>
                      </Td>
                      <Td right>{fmtMoney(p.floor)} <span className="block text-[11px] text-muted">baseline {fmtMoney(p.baseline_floor)}</span></Td>
                      <Td>
                        <Badge tone={p.status === "active" ? "good" : p.status === "rolled_back" ? "bad" : p.status === "paused" ? "warn" : "neutral"}>{p.status.replace("_", " ")}</Badge>
                      </Td>
                      <Td right>
                        <div className="flex justify-end gap-1">
                          {p.status !== "active" && <Button variant="secondary" onClick={() => setStatus(p, "active")}>Activate</Button>}
                          {p.status === "active" && <Button variant="secondary" onClick={() => setStatus(p, "paused")}>Pause</Button>}
                          {p.status !== "rolled_back" && <Button variant="danger" onClick={() => setStatus(p, "rolled_back")}>Roll back</Button>}
                        </div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>

        <Card title="Integration requirements" subtitle="What each capability needs from the customer's systems.">
          <table className="w-full">
            <thead><tr><Th>Capability</Th><Th>Required fields</Th><Th>Typical source</Th></tr></thead>
            <tbody>
              {REQUIREMENTS.map((r) => (
                <tr key={r.need}><Td className="font-medium">{r.need}</Td><Td className="text-xs text-ink2">{r.fields}</Td><Td className="text-xs text-ink2">{r.source}</Td></tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 grid gap-3 text-xs text-ink2 md:grid-cols-2">
            <Notice tone="info" title="Integration path (not implemented as live connections)">
              1) Scheduled export of auction logs → import API. 2) Simulator and experiments produce candidate policies. 3) A randomised experiment runs in the auction path
              using the same hash assignment. 4) The decision endpoint (or a policy table it publishes) is called from a Prebid Server module or SSP floor service, always with a
              fallback floor.
            </Notice>
            <Notice tone="warn" title="Before any production or multi-tenant use">
              Replace demo mode with real authentication (OAuth2/OIDC or managed API keys) and per-tenant authorisation; move secrets to a secrets manager; move metadata to
              PostgreSQL with row-level tenant isolation and data to per-tenant object-storage prefixes with encryption; add audit logging and data-retention controls.
              Customer datasets are never pooled and no cross-customer model is trained.
            </Notice>
          </div>
        </Card>

        <Card title="Endpoints" subtitle="Live from the API's OpenAPI specification.">
          {spec.loading && !spec.data && <Spinner />}
          {spec.error && <ErrorBanner message={spec.error} />}
          <table className="w-full">
            <thead><tr><Th>Method</Th><Th>Path</Th><Th>Area</Th><Th>Summary</Th></tr></thead>
            <tbody>
              {paths.map((p) => (
                <tr key={p.method + p.path}>
                  <Td><Badge tone={METHOD_TONE[p.method] ?? "neutral"}>{p.method.toUpperCase()}</Badge></Td>
                  <Td className="font-mono text-xs">{p.path}</Td>
                  <Td className="text-xs text-ink2">{p.tag}</Td>
                  <Td className="text-xs text-ink2">{p.summary}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </>
  );
}
