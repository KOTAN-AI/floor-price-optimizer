"""Descriptive analytics: overview dashboard and inventory intelligence.

Descriptive only. Segment flags describe what was observed; they make no causal
claim about why a segment performs as it does.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ..domain.capabilities import capability_map
from ..domain.dataset import Dataset
from ..domain.metrics import METRIC_DEFINITIONS, clean_float, compute_kpis, grouped_kpis, to_jsonable
from ..domain.schema import DIMENSION_LABELS, DIMENSIONS
from ..domain.synthetic import SYNTHETIC_LABEL

MIN_SEGMENT_OBS = 1000  # below this, a segment is flagged as insufficient for a recommendation
FLOOR_BANDS = [0, 0.25, 0.5, 1, 2, 3, 5, 8, 12, np.inf]


def data_source(ds: Dataset) -> dict[str, Any]:
    if ds.meta.is_synthetic:
        return {"kind": "synthetic", "label": "Demo data", "detail": SYNTHETIC_LABEL}
    return {"kind": "uploaded", "label": "Uploaded historical data",
            "detail": f"Imported from {ds.meta.source_filename or 'an uploaded file'}; values are as recorded."}


def apply_filters(frame: pd.DataFrame, filters: dict[str, list[str]] | None,
                  start: str | None = None, end: str | None = None) -> pd.DataFrame:
    out = frame
    for dim, values in (filters or {}).items():
        if dim not in DIMENSIONS:
            raise ValueError(f"Unknown dimension '{dim}'.")
        if not values:
            continue
        if dim not in out.columns:
            raise ValueError(f"Dimension '{dim}' is not available in this dataset.")
        out = out[out[dim].astype(str).isin([str(v) for v in values])]
    if (start or end) and "event_timestamp" in out.columns:
        ts = out["event_timestamp"]
        if start:
            out = out[ts >= pd.Timestamp(start, tz="UTC")]
            ts = out["event_timestamp"]
        if end:
            out = out[ts < pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)]
    return out


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    recs = []
    for row in df.to_dict(orient="records"):
        recs.append({k: (clean_float(v) if isinstance(v, (float, np.floating)) else
                         (int(v) if isinstance(v, (np.integer,)) else v)) for k, v in row.items()})
    return recs


def floor_band_labels(values: pd.Series) -> pd.Series:
    labels = [f"{FLOOR_BANDS[i]:g}–{FLOOR_BANDS[i + 1]:g}" if np.isfinite(FLOOR_BANDS[i + 1])
              else f"{FLOOR_BANDS[i]:g}+" for i in range(len(FLOOR_BANDS) - 1)]
    return pd.cut(values, bins=FLOOR_BANDS, labels=labels, right=False).astype(str)


def overview(ds: Dataset, filters: dict[str, list[str]] | None = None) -> dict[str, Any]:
    m = apply_filters(ds.measure_frame(), filters)
    caps = capability_map(ds)
    kpis = compute_kpis(m).to_dict()
    if not caps["fill_rate"].supported:
        kpis["fill_rate"] = kpis["no_fill_rate"] = None
    result: dict[str, Any] = {
        "dataset_id": ds.meta.dataset_id,
        "data_source": data_source(ds),
        "currency": ds.meta.currency,
        "unit_note": f"Prices are CPM in {ds.meta.currency} (per 1,000 impressions). Revenue is in "
                     f"{ds.meta.currency}. RPM = revenue per 1,000 eligible opportunities.",
        "kpis": {k: clean_float(v) if k != "opportunities" else v for k, v in kpis.items()},
        "definitions": METRIC_DEFINITIONS,
        "price_basis": ds.meta.price_basis.value,
        "capabilities": [c.to_dict() for c in caps.values()],
        "timeseries": [],
        "floor_distribution": [],
        "by_inventory_type": [],
        "by_device": [],
        "top_segments": [],
    }
    if "event_timestamp" in m.columns and m["event_timestamp"].notna().any():
        mm = m[m["event_timestamp"].notna()].copy()
        span_days = (mm["event_timestamp"].max() - mm["event_timestamp"].min()).days
        freq = "D" if span_days <= 120 else "W"
        mm["period"] = mm["event_timestamp"].dt.tz_convert("UTC").dt.floor("D") if freq == "D" else \
            mm["event_timestamp"].dt.tz_convert("UTC").dt.to_period("W").dt.start_time.dt.tz_localize("UTC")
        ts = grouped_kpis(mm, "period")
        ts["period"] = ts["period"].dt.strftime("%Y-%m-%d")
        result["timeseries"] = _records(ts)
        result["timeseries_granularity"] = "day" if freq == "D" else "week"
    if "existing_floor_price" in m.columns and m["existing_floor_price"].notna().any():
        mm = m[m["existing_floor_price"].notna()].copy()
        mm["floor_band"] = floor_band_labels(mm["existing_floor_price"])
        fb = grouped_kpis(mm, "floor_band")
        order = {lab: i for i, lab in enumerate(floor_band_labels(pd.Series(FLOOR_BANDS[:-1])).tolist())}
        fb = fb.sort_values("floor_band", key=lambda s: s.map(order))
        fb["share"] = fb["opportunities"] / max(fb["opportunities"].sum(), 1)
        result["floor_distribution"] = _records(fb)
    for dim, key in (("inventory_type", "by_inventory_type"), ("device_type", "by_device")):
        if dim in m.columns:
            result[key] = _records(grouped_kpis(m, dim).sort_values("opportunities", ascending=False))
    if "placement_id" in m.columns:
        seg = grouped_kpis(m, "placement_id").sort_values("revenue", ascending=False, na_position="last")
        result["top_segments"] = _records(seg.head(15))
    return to_jsonable(result)


def dimensions(ds: Dataset) -> dict[str, Any]:
    t = ds.table
    out = []
    for d in ds.dimensions:
        counts = t[d].astype(str).value_counts()
        out.append({"key": d, "label": DIMENSION_LABELS[d],
                    "values": [{"value": v, "count": int(c)} for v, c in counts.items()][:200]})
    extra = []
    if ds.meta.has("existing_floor_price"):
        extra.append({"key": "floor_band", "label": "Floor-price band"})
    if ds.meta.has("event_timestamp"):
        extra.append({"key": "day_of_week", "label": "Day of week"})
        extra.append({"key": "hour", "label": "Hour of day (UTC)"})
    rng = None
    if ds.meta.has("event_timestamp"):
        ts = t["event_timestamp"].dropna()
        if len(ts):
            rng = {"start": ts.min().strftime("%Y-%m-%d"), "end": ts.max().strftime("%Y-%m-%d")}
    return to_jsonable({"dimensions": out, "derived_dimensions": extra, "date_range": rng})


def _with_derived(m: pd.DataFrame, group_by: list[str]) -> pd.DataFrame:
    m = m.copy()
    if "floor_band" in group_by:
        if "existing_floor_price" not in m.columns:
            raise ValueError("Floor bands need an existing floor price.")
        m["floor_band"] = floor_band_labels(m["existing_floor_price"])
    if "day_of_week" in group_by or "hour" in group_by:
        if "event_timestamp" not in m.columns:
            raise ValueError("Time dimensions need event timestamps.")
        m["day_of_week"] = m["event_timestamp"].dt.day_name()
        m["hour"] = m["event_timestamp"].dt.hour
    return m


def segment_flags(row: pd.Series, overall: dict[str, float | None], cv: float | None) -> list[dict[str, str]]:
    """Observable characteristics only, relative to the filtered population."""
    flags: list[dict[str, str]] = []
    n = row["opportunities"]
    if n < MIN_SEGMENT_OBS:
        flags.append({"key": "insufficient_data", "label": "Insufficient observations",
                      "detail": f"{int(n):,} opportunities (< {MIN_SEGMENT_OBS:,}); estimates are unreliable."})
        return flags
    fr, cpm, bids = row.get("fill_rate"), row.get("avg_winning_cpm"), row.get("avg_bids")
    of, oc, ob = overall.get("fill_rate"), overall.get("avg_winning_cpm"), overall.get("avg_bids")
    if fr is not None and cpm is not None and of and oc and pd.notna(fr) and pd.notna(cpm):
        if fr >= of + 0.05 and cpm <= oc * 0.85:
            flags.append({"key": "high_fill_low_price", "label": "High fill, low price",
                          "detail": "Fills above average at below-average prices; the floor may rarely bind."})
        if fr <= of - 0.10 and cpm >= oc * 1.15:
            flags.append({"key": "low_fill_high_price", "label": "Low fill, high price",
                          "detail": "Below-average fill with above-average prices; the floor may be "
                                    "excluding demand."})
        elif fr <= of - 0.15:
            flags.append({"key": "low_fill", "label": "Low fill",
                          "detail": "Fill is well below the average of the current selection."})
    if bids is not None and ob and pd.notna(bids) and bids <= ob * 0.6:
        flags.append({"key": "low_participation", "label": "Low bid participation",
                      "detail": f"{bids:.1f} bids per auction vs {ob:.1f} overall; floors matter more in thin auctions."})
    if cv is not None and cv >= 0.25:
        flags.append({"key": "volatile", "label": "Variable performance",
                      "detail": f"Daily RPM varies {cv:.0%} (coefficient of variation)."})
    return flags


def segments(ds: Dataset, group_by: list[str], filters: dict[str, list[str]] | None = None,
             start: str | None = None, end: str | None = None, limit: int = 500) -> dict[str, Any]:
    if not group_by:
        raise ValueError("Choose at least one dimension to group by.")
    valid = set(ds.dimensions) | {"floor_band", "day_of_week", "hour"}
    for g in group_by:
        if g not in valid:
            raise ValueError(f"Cannot group by '{g}' for this dataset.")
    m = apply_filters(ds.measure_frame(), filters, start, end)
    m = _with_derived(m, group_by)
    overall = compute_kpis(m).to_dict()
    if m.empty:
        return {"group_by": group_by, "overall": overall, "segments": [], "data_source": data_source(ds),
                "total_segments": 0}
    seg = grouped_kpis(m, group_by)
    # Daily RPM variability per segment (needs time + revenue).
    cvs: dict[tuple, float] = {}
    if "event_timestamp" in m.columns and ds.meta.revenue_available:
        mm = m.assign(_day=m["event_timestamp"].dt.floor("D"))
        daily = mm.groupby(group_by + ["_day"], observed=True)[["revenue", "opportunities"]].sum()
        daily = daily[daily["opportunities"] >= 50]
        daily["rpm"] = daily["revenue"] / daily["opportunities"] * 1000
        stats = daily.groupby(level=list(range(len(group_by))))["rpm"].agg(["mean", "std", "count"])
        for key, r in stats.iterrows():
            if r["count"] >= 7 and r["mean"] > 0:
                cvs[key if isinstance(key, tuple) else (key,)] = float(r["std"] / r["mean"])
    rows = []
    for _, r in seg.iterrows():
        key = tuple(r[g] for g in group_by)
        rec = {g: (None if pd.isna(r[g]) else str(r[g])) for g in group_by}
        for c in ("opportunities", "fill_rate", "no_fill_rate", "avg_winning_cpm", "revenue", "rpm", "avg_bids"):
            rec[c] = int(r[c]) if c == "opportunities" else clean_float(r[c])
        rec["segment_key"] = "|".join(f"{g}={rec[g]}" for g in group_by)
        rec["rpm_cv"] = clean_float(cvs.get(key))
        rec["flags"] = segment_flags(r, overall, cvs.get(key))
        rec["share_of_revenue"] = clean_float(r["revenue"] / overall["revenue"]) if overall.get("revenue") else None
        rows.append(rec)
    rows.sort(key=lambda x: (x["revenue"] is None, -(x["revenue"] or 0), -x["opportunities"]))
    return to_jsonable({"group_by": group_by, "overall": {k: clean_float(v) if k != "opportunities" else v
                                              for k, v in overall.items()},
            "segments": rows[:limit], "total_segments": len(rows), "min_segment_obs": MIN_SEGMENT_OBS,
            "data_source": data_source(ds)})


def segment_detail(ds: Dataset, filters: dict[str, list[str]]) -> dict[str, Any]:
    """Drill-down for one segment: trend, floor bands, bid participation."""
    m = apply_filters(ds.measure_frame(), filters)
    t = apply_filters(ds.table, filters)
    k = compute_kpis(m).to_dict()
    out: dict[str, Any] = {"filters": filters, "kpis": {kk: clean_float(v) if kk != "opportunities" else v
                                                        for kk, v in k.items()},
                           "data_source": data_source(ds), "timeseries": [], "floor_bands": [],
                           "bid_count_distribution": [], "floor_stats": None, "warnings": []}
    if k["opportunities"] < MIN_SEGMENT_OBS:
        out["warnings"].append(f"Only {k['opportunities']:,} opportunities: too few for a reliable recommendation "
                               f"(minimum {MIN_SEGMENT_OBS:,}).")
    if "event_timestamp" in m.columns and len(m):
        mm = m.assign(period=m["event_timestamp"].dt.floor("D"))
        ts = grouped_kpis(mm, "period")
        ts["period"] = ts["period"].dt.strftime("%Y-%m-%d")
        out["timeseries"] = _records(ts)
    if "existing_floor_price" in m.columns and len(m):
        mm = m.assign(floor_band=floor_band_labels(m["existing_floor_price"]))
        out["floor_bands"] = _records(grouped_kpis(mm, "floor_band"))
        f = m["existing_floor_price"].dropna()
        if len(f):
            out["floor_stats"] = {"median": clean_float(f.median()), "p10": clean_float(f.quantile(0.1)),
                                  "p90": clean_float(f.quantile(0.9)), "distinct": int(f.round(2).nunique())}
    if ds.meta.has("bid_count") and len(t):
        bc = t["bid_count"].dropna().astype(int).clip(upper=10)
        dist = bc.value_counts().sort_index()
        out["bid_count_distribution"] = [{"bids": ("10+" if b == 10 else str(b)), "auctions": int(c)}
                                         for b, c in dist.items()]
    return to_jsonable(out)
