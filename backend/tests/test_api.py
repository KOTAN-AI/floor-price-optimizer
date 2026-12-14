"""API integration tests: the full demo workflow, validation, errors and tenant isolation."""

import io

VALID_CSV = b"""auction_id,ts,placement,device,geo,floor,bids,top_bid,second_bid,filled,price_paid,revenue
a1,2026-08-01T10:00:00Z,p1,mobile,US,1.00,3,2.50,1.80,true,1.80,0.0018
a2,2026-08-01T11:00:00Z,p1,desktop,US,1.00,1,0.80,,false,,0
a3,2026-08-02T09:00:00Z,p2,mobile,GB,0.50,2,1.20,0.70,true,0.70,0.0007
"""


def test_health_and_openapi(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["demo_mode"]
    spec = client.get("/openapi.json").json()
    for path in ["/api/v1/datasets", "/api/v1/datasets/upload", "/api/v1/datasets/{dataset_id}/summary",
                 "/api/v1/inventory/segments", "/api/v1/simulation/run", "/api/v1/models/train", "/api/v1/models",
                 "/api/v1/models/{model_id}", "/api/v1/recommendations", "/api/v1/experiments",
                 "/api/v1/experiments/{experiment_id}", "/api/v1/decisions/floor"]:
        assert path in spec["paths"], path


def test_demo_workflow(client, demo_dataset_id):
    ds = demo_dataset_id
    listed = client.get("/api/v1/datasets").json()
    assert listed[0]["source_kind"] == "synthetic"
    ov = client.get(f"/api/v1/datasets/{ds}/overview").json()
    assert ov["data_source"]["kind"] == "synthetic"
    assert ov["kpis"]["opportunities"] == 20_000
    assert 0 < ov["kpis"]["fill_rate"] < 1
    assert len(ov["timeseries"]) == 14

    # filters change results
    all_segs = client.get("/api/v1/inventory/segments", params={"dataset_id": ds, "group_by": "placement_id"}).json()
    us = client.get("/api/v1/inventory/segments",
                    params={"dataset_id": ds, "group_by": "placement_id", "country": "US"}).json()
    assert us["overall"]["opportunities"] < all_segs["overall"]["opportunities"]
    flags = {f["key"] for s in all_segs["segments"] for f in s["flags"]}
    assert "insufficient_data" in flags or "low_participation" in flags

    body = {"dataset_id": ds, "filters": {"placement_id": ["nw-article-native"]},
            "constraints": {"objective": "balanced"}}
    sim = client.post("/api/v1/simulation/run", json=body)
    assert sim.status_code == 200, sim.text
    rec = client.post("/api/v1/recommendations", json=body).json()
    assert rec == sim.json()["recommendation"]
    assert rec["action"] in ("change_floor", "retain_baseline")

    m = client.post("/api/v1/models/train", json={"dataset_id": ds, "max_iter": 40})
    assert m.status_code == 201 and m.json()["status"] == "trained"
    mid = m.json()["model_id"]
    assert client.get(f"/api/v1/models/{mid}").json()["version"] == 1
    model_sim = client.post("/api/v1/simulation/run", json={**body, "method": "model"})
    assert model_sim.json()["result_kind"] == "model_prediction"

    exp = client.post("/api/v1/experiments", json={
        "name": "native floor test", "dataset_id": ds, "filters": {"placement_id": ["nw-article-native"]},
        "baseline_floor": 1.2, "treatment_floor": 1.0})
    assert exp.status_code == 201
    e = exp.json()
    assert e["config"]["treatment_allocation"] == 0.05 and e["simulated_result"] is None
    run = client.post(f"/api/v1/experiments/{e['experiment_id']}/simulate").json()
    assert run["simulated_result"]["result_kind"] == "simulated_experiment"
    assert client.get(f"/api/v1/experiments/{e['experiment_id']}").json()["status"].startswith("simulated")
    # Identical definitions reproduce the same randomisation and result.
    e2 = client.post("/api/v1/experiments", json={
        "name": "native floor test", "dataset_id": ds, "filters": {"placement_id": ["nw-article-native"]},
        "baseline_floor": 1.2, "treatment_floor": 1.0}).json()
    run2 = client.post(f"/api/v1/experiments/{e2['experiment_id']}/simulate").json()
    assert run2["simulated_result"]["arms"] == run["simulated_result"]["arms"]

    pol = client.post("/api/v1/policies", json={"dataset_id": ds, "segment": {"placement_id": ["nw-article-native"]},
                                                "floor": 1.0, "baseline_floor": 1.2}).json()
    d = client.post("/api/v1/decisions/floor", json={"context": {"placement_id": "nw-article-native"},
                                                     "default_floor": 1.2}).json()
    assert d["source"] == "fallback_default"  # draft policies are not served
    client.post(f"/api/v1/policies/{pol['policy_id']}/status", json={"status": "active"})
    d = client.post("/api/v1/decisions/floor", json={"context": {"placement_id": "nw-article-native"},
                                                     "default_floor": 1.2}).json()
    assert d["source"] == "policy" and d["floor"] == 1.0 and d["server_latency_ms"] >= 0
    client.post(f"/api/v1/policies/{pol['policy_id']}/status", json={"status": "rolled_back"})
    d = client.post("/api/v1/decisions/floor", json={"context": {"placement_id": "nw-article-native"},
                                                     "default_floor": 1.2}).json()
    assert d["floor"] == 1.2


def test_upload_validate_import(client):
    up = client.post("/api/v1/datasets/upload", files={"file": ("a.csv", io.BytesIO(VALID_CSV), "text/csv")})
    assert up.status_code == 201
    u = up.json()
    assert u["rows"] == 3 and len(u["preview"]) == 3
    body = {"upload_id": u["upload_id"], "mapping": u["suggested_mapping"], "granularity": "auction",
            "auction_type": "second_price"}
    rep = client.post("/api/v1/datasets/validate", json=body).json()
    assert rep["ok"], rep["errors"]
    imp = client.post("/api/v1/datasets/import", json={**body, "name": "My upload"})
    assert imp.status_code == 201
    meta = imp.json()["dataset"]
    assert meta["source_kind"] == "uploaded"
    ov = client.get(f"/api/v1/datasets/{meta['dataset_id']}/overview").json()
    assert ov["data_source"]["kind"] == "uploaded"
    assert ov["kpis"]["opportunities"] == 3


def test_import_rejects_invalid_mapping(client):
    u = client.post("/api/v1/datasets/upload", files={"file": ("a.csv", io.BytesIO(VALID_CSV), "text/csv")}).json()
    r = client.post("/api/v1/datasets/import", json={"upload_id": u["upload_id"], "mapping": {"placement_id": "placement"},
                                                     "granularity": "auction"})
    assert r.status_code == 422
    assert r.json()["detail"]["report"]["errors"][0]["code"] == "missing_required_field"
    assert client.get("/api/v1/datasets").json() == []


def test_upload_errors(client):
    r = client.post("/api/v1/datasets/upload", files={"file": ("a.csv", io.BytesIO(b""), "text/csv")})
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    r = client.post("/api/v1/datasets/upload", files={"file": ("a.json", io.BytesIO(b"{}"), "application/json")})
    assert r.status_code == 400


def test_request_validation_errors(client, demo_dataset_id):
    r = client.post("/api/v1/simulation/run", json={"dataset_id": demo_dataset_id, "filters": {"bogus": ["x"]}})
    assert r.status_code == 422
    r = client.post("/api/v1/simulation/run", json={"dataset_id": demo_dataset_id,
                                                    "constraints": {"min_fill_rate": 1.5}})
    assert r.status_code == 422
    r = client.post("/api/v1/simulation/run", json={"dataset_id": demo_dataset_id,
                                                    "filters": {"placement_id": ["does-not-exist"]}})
    assert r.status_code == 422 and "No auctions" in r.json()["detail"]
    r = client.post("/api/v1/experiments", json={"name": "x", "dataset_id": demo_dataset_id, "baseline_floor": 1,
                                                 "treatment_floor": 2, "treatment_allocation": 0.9})
    assert r.status_code == 422
    assert client.get("/api/v1/models/mdl_missing").status_code == 404
    assert client.get("/api/v1/datasets/../../etc").status_code == 404


def test_tenant_isolation(client):
    a = {"X-API-Key": "key-a"}
    b = {"X-API-Key": "key-b"}
    ds = client.post("/api/v1/datasets/synthetic", json={"n_events": 2000, "n_days": 7}, headers=a).json()["dataset_id"]
    assert client.get(f"/api/v1/datasets/{ds}", headers=a).status_code == 200
    assert client.get(f"/api/v1/datasets/{ds}", headers=b).status_code == 404
    assert client.get("/api/v1/datasets", headers=b).json() == []
    assert client.post("/api/v1/simulation/run", json={"dataset_id": ds}, headers=b).status_code == 404
    # A client-supplied tenant header is ignored; only the API key decides.
    assert client.get(f"/api/v1/datasets/{ds}", headers={**b, "X-Tenant-ID": "tenant-a"}).status_code == 404
    assert client.get("/api/v1/datasets", headers={"X-API-Key": "wrong"}).status_code == 401
    # Demo tenant (no key) does not see tenant-a data either.
    assert client.get(f"/api/v1/datasets/{ds}").status_code == 404


def test_auth_required_when_demo_mode_off(tmp_path):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app
    c = TestClient(create_app(Settings(data_dir=tmp_path, demo_mode=False, demo_tenant="demo")))
    assert c.get("/api/v1/datasets").status_code == 401
