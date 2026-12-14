"""CSV ingestion: parse, profile, map, validate and convert to the canonical schema.

Nothing is invented. A canonical field is either mapped from a source column,
derived by a rule that is recorded in the field provenance, or left absent.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field as dc_field
from typing import Any

import numpy as np
import pandas as pd

from .schema import (
    AUCTION_COLUMNS,
    FIELDS_BY_NAME,
    AuctionType,
    FieldProvenance,
    FieldType,
    Granularity,
    PriceBasis,
    Provenance,
    fields_for,
)
from .units import PLAUSIBLE_MEDIAN_CPM, PriceUnit, RevenueUnit, price_to_cpm, revenue_to_currency, suggest_price_unit

ALLOWED_EXTENSIONS = (".csv", ".tsv", ".txt")
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "\\n", "-", "nat"}
TRUE_TOKENS = {"1", "true", "t", "yes", "y"}
FALSE_TOKENS = {"0", "false", "f", "no", "n"}
PREVIEW_ROWS = 10
MAX_EXAMPLES = 5


class IngestionError(ValueError):
    """A file that cannot be read at all (as opposed to a validation finding)."""


@dataclass
class Issue:
    code: str
    message: str
    field: str | None = None
    count: int | None = None
    examples: list[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "field": self.field,
                "count": self.count, "examples": self.examples}


# --------------------------------------------------------------------------- parsing


@dataclass
class ParsedFile:
    frame: pd.DataFrame  # every cell a string; missing tokens normalised to ""
    delimiter: str
    detected_format: str  # "generic"; source-specific connectors can set their own name
    has_header: bool


def parse_file(content: bytes, filename: str, max_bytes: int) -> ParsedFile:
    name = (filename or "").lower()
    if not name.endswith(ALLOWED_EXTENSIONS):
        raise IngestionError(
            f"Unsupported file type '{filename}'. Upload a .csv, .tsv or .txt file with one row per record."
        )
    if len(content) == 0:
        raise IngestionError("The file is empty.")
    if len(content) > max_bytes:
        raise IngestionError(
            f"The file is {len(content) / 1e6:.1f} MB; the limit is {max_bytes / 1e6:.0f} MB. "
            "Upload a sample or a pre-aggregated extract."
        )
    if b"\x00" in content[:4096]:
        raise IngestionError("The file looks binary (it contains NUL bytes). Export it as plain-text CSV.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    first_line = text.splitlines()[0] if text.strip() else ""
    if not first_line.strip():
        raise IngestionError("The file has no data rows.")

    counts = {d: first_line.count(d) for d in (",", "\t", ";", "|")}
    delimiter = max(counts, key=counts.get) if max(counts.values()) > 0 else ","

    detected = "generic"
    has_header = True

    try:
        df = pd.read_csv(
            io.StringIO(text), sep=delimiter, dtype=str, keep_default_na=False, na_filter=False,
            header=0, skipinitialspace=True,
            on_bad_lines="error", engine="python" if delimiter in (";", "|") else "c",
        )
    except pd.errors.ParserError as e:
        raise IngestionError(f"CSV parsing failed: {e}. Check the delimiter and that every row has "
                             "the same number of columns as the header.") from e
    except Exception as e:  # pragma: no cover - defensive
        raise IngestionError(f"Could not read the file: {e}") from e

    if df.shape[1] == 0:
        raise IngestionError("No columns were found.")
    df.columns = [str(c).strip() for c in df.columns]
    if len(set(df.columns)) != len(df.columns):
        dupes = sorted({c for c in df.columns if list(df.columns).count(c) > 1})
        raise IngestionError(f"Duplicate column names: {', '.join(dupes)}. Rename them and re-upload.")
    df = df.apply(lambda s: s.str.strip())
    df = df.mask(df.apply(lambda s: s.str.lower().isin(MISSING_TOKENS)), "")
    return ParsedFile(df, delimiter, detected, has_header)


# --------------------------------------------------------------------------- profiling

_NUMERIC_RE = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def _infer_type(values: pd.Series) -> str:
    v = values[values != ""]
    if v.empty:
        return "empty"
    sample = v.head(2000)
    lower = sample.str.lower()
    if lower.isin(TRUE_TOKENS | FALSE_TOKENS).all() and lower.nunique() <= 2:
        return "boolean"
    numeric_share = sample.str.match(_NUMERIC_RE).mean()
    if numeric_share >= 0.95:
        if sample.str.fullmatch(r"\d{17}").all():
            return "timestamp"
        return "integer" if sample.str.fullmatch(r"[-+]?\d+").mean() >= 0.95 else "number"
    parsed = pd.to_datetime(sample, errors="coerce", utc=True, format="mixed")
    if parsed.notna().mean() >= 0.9:
        return "timestamp"
    return "string"


def profile_columns(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    n = len(df)
    for col in df.columns:
        s = df[col]
        missing = int((s == "").sum())
        nonempty = s[s != ""]
        out.append({
            "name": col,
            "inferred_type": _infer_type(s),
            "missing_count": missing,
            "missing_pct": (missing / n * 100.0) if n else 0.0,
            "unique_count": int(nonempty.nunique()),
            "sample_values": nonempty.drop_duplicates().head(5).tolist(),
        })
    return out


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_UNIT_SUFFIX = re.compile(r"(cpm|usd|eur|gbp|cny|micros|amount|value)+$")


def _norm_loose(name: str) -> str:
    """Normalised name with unit suffixes removed: 'floor_cpm' -> 'floor', 'revenue_usd' -> 'revenue'."""
    n = _norm(name)
    stripped = _UNIT_SUFFIX.sub("", n)
    return stripped or n


def suggest_mapping(columns: list[str], detected_format: str = "generic") -> dict[str, str]:
    # Exact (normalised) matches first, then matches ignoring unit suffixes.
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for norm in (_norm, _norm_loose):
        by_norm: dict[str, str] = {}
        for c in columns:
            by_norm.setdefault(norm(c), c)
        for spec in FIELDS_BY_NAME.values():
            if spec.name in mapping:
                continue
            for candidate in (spec.name, *spec.aliases):
                src = by_norm.get(_norm(candidate))
                if src and src not in used:
                    mapping[spec.name] = src
                    used.add(src)
                    break
    return mapping


def suggest_granularity(mapping: dict[str, str]) -> Granularity:
    if "opportunities" in mapping:
        return Granularity.AGGREGATE
    if "bid_price" in mapping and "event_id" in mapping:
        return Granularity.BID
    return Granularity.AUCTION


# --------------------------------------------------------------------------- validation


@dataclass
class ImportOptions:
    mapping: dict[str, str]
    granularity: Granularity
    price_unit: PriceUnit = PriceUnit.CPM
    revenue_unit: RevenueUnit = RevenueUnit.CURRENCY
    auction_type: AuctionType = AuctionType.UNKNOWN
    currency: str = "USD"
    timezone: str = "UTC"
    derive_revenue_from_price: bool = False
    drop_invalid_rows: bool = False


@dataclass
class BuildResult:
    errors: list[Issue]
    warnings: list[Issue]
    info: list[Issue]
    input_rows: int
    valid_rows: int
    dropped_rows: int
    table: pd.DataFrame | None = None
    bids: pd.DataFrame | None = None
    provenance: list[FieldProvenance] = dc_field(default_factory=list)
    price_basis: PriceBasis = PriceBasis.NONE
    currency: str = "USD"
    stored_granularity: Granularity = Granularity.AUCTION
    below_floor_bids_censored: bool | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def _examples(raw: pd.Series, mask: pd.Series) -> list[str]:
    idx = mask[mask].index[:MAX_EXAMPLES]
    # +2: 1-based numbering plus the header row, matching what a spreadsheet shows.
    return [f"row {i + 2}: '{raw.loc[i]}'" for i in idx]


def _parse_timestamps(raw: pd.Series, tz: str) -> pd.Series:
    nonempty = raw[raw != ""]
    out = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns, UTC]")
    if nonempty.empty:
        return out
    if nonempty.str.fullmatch(r"\d{17}").all():  # yyyyMMddHHmmssSSS
        parsed = pd.to_datetime(nonempty, format="%Y%m%d%H%M%S%f", errors="coerce")
    elif nonempty.str.fullmatch(r"\d{13}").all():
        parsed = pd.to_datetime(nonempty.astype("int64"), unit="ms", errors="coerce", utc=True)
    elif nonempty.str.fullmatch(r"\d{10}").all():
        parsed = pd.to_datetime(nonempty.astype("int64"), unit="s", errors="coerce", utc=True)
    else:
        parsed = pd.Series(pd.NaT, index=nonempty.index, dtype="object")
        aware = nonempty.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True)
        if aware.any():
            parsed.loc[aware] = pd.to_datetime(nonempty[aware], errors="coerce", utc=True, format="mixed")
        if (~aware).any():
            naive = pd.to_datetime(nonempty[~aware], errors="coerce", format="mixed")
            parsed.loc[~aware] = naive.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        parsed = pd.to_datetime(parsed, utc=True)
    if getattr(parsed.dt, "tz", None) is None:
        parsed = parsed.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    else:
        parsed = parsed.dt.tz_convert("UTC")
    out.loc[nonempty.index] = parsed.astype("datetime64[ns, UTC]")
    return out


def _parse_bool(raw: pd.Series) -> tuple[pd.Series, pd.Series]:
    lower = raw.str.lower()
    val = pd.Series(pd.NA, index=raw.index, dtype="boolean")
    val[lower.isin(TRUE_TOKENS)] = True
    val[lower.isin(FALSE_TOKENS)] = False
    invalid = (raw != "") & val.isna()
    return val, invalid


def build_dataset(raw: pd.DataFrame, opts: ImportOptions) -> BuildResult:
    errors: list[Issue] = []
    warnings: list[Issue] = []
    info: list[Issue] = []
    n_in = len(raw)
    res = BuildResult(errors, warnings, info, n_in, 0, 0, currency=opts.currency.upper().strip() or "USD")
    if n_in == 0:
        errors.append(Issue("empty_dataset", "The file has a header but no data rows."))
        return res

    g = Granularity(opts.granularity)
    allowed = {f.name for f in fields_for(g)}
    mapping = {k: v for k, v in opts.mapping.items() if v}
    for canon, src in mapping.items():
        if canon not in FIELDS_BY_NAME:
            errors.append(Issue("unknown_field", f"'{canon}' is not a canonical field.", canon))
        elif canon not in allowed:
            errors.append(Issue("field_not_applicable",
                                f"'{canon}' does not apply to {g.value}-level data; unmap it or change the "
                                "declared granularity.", canon))
        if src not in raw.columns:
            errors.append(Issue("unknown_column", f"Source column '{src}' is not in the file.", canon))
    srcs = list(mapping.values())
    for dup in sorted({s for s in srcs if srcs.count(s) > 1}):
        errors.append(Issue("column_mapped_twice",
                            f"Column '{dup}' is mapped to more than one field: "
                            f"{', '.join(k for k, v in mapping.items() if v == dup)}."))

    outcome_fields = {"auction_filled", "clearing_price", "winning_bid_price", "revenue"}
    if g == Granularity.AUCTION and not outcome_fields & mapping.keys():
        errors.append(Issue("missing_required_field",
                            "Map at least one auction outcome field (auction_filled, clearing_price, "
                            "winning_bid_price or revenue); without one there is nothing to analyse."))
    if g == Granularity.BID:
        for req in ("event_id", "bid_price"):
            if req not in mapping:
                errors.append(Issue("missing_required_field",
                                    f"Bid-level data requires '{req}' so bids can be grouped into auctions.", req))
    if g == Granularity.AGGREGATE and "opportunities" not in mapping:
        errors.append(Issue("missing_required_field",
                            "Aggregated data requires 'opportunities' (eligible auction count) as the "
                            "denominator for fill rate and revenue per 1,000 opportunities.", "opportunities"))
    if errors:
        return res

    # ---- per-field conversion
    invalid_rows = pd.Series(False, index=raw.index)
    cols: dict[str, pd.Series] = {}

    def flag(code: str, msg: str, fld: str, mask: pd.Series, src_series: pd.Series) -> None:
        nonlocal invalid_rows
        cnt = int(mask.sum())
        if cnt == 0:
            return
        issue = Issue(code, msg, fld, cnt, _examples(src_series, mask))
        (warnings if opts.drop_invalid_rows else errors).append(issue)
        invalid_rows |= mask

    for canon, src in mapping.items():
        spec = FIELDS_BY_NAME[canon]
        s = raw[src]
        if spec.type in (FieldType.FLOAT, FieldType.INT):
            num = pd.to_numeric(s.where(s != ""), errors="coerce")
            flag("invalid_numeric",
                 f"'{src}' (→ {canon}) has non-numeric values. Fix them, unmap the column, or enable "
                 "'drop invalid rows'.", canon, (s != "") & num.isna(), s)
            if spec.is_price or spec.is_money or canon in ("bid_count", "opportunities", "impressions"):
                flag("negative_value", f"'{src}' (→ {canon}) has negative values, which are not valid "
                     "for prices, revenue or counts.", canon, num < 0, s)
            if spec.type == FieldType.INT:
                flag("non_integer", f"'{src}' (→ {canon}) must contain whole numbers.", canon,
                     num.notna() & (num % 1 != 0), s)
            cols[canon] = num.astype("float64")
        elif spec.type == FieldType.BOOL:
            val, invalid = _parse_bool(s)
            flag("invalid_boolean", f"'{src}' (→ {canon}) must be true/false, yes/no or 1/0.",
                 canon, invalid, s)
            cols[canon] = val
        elif spec.type == FieldType.TIMESTAMP:
            try:
                ts = _parse_timestamps(s, opts.timezone)
            except Exception as e:
                errors.append(Issue("invalid_timezone", f"Could not apply timezone '{opts.timezone}': {e}",
                                    canon))
                return res
            flag("invalid_timestamp", f"'{src}' has values that are not recognisable dates/times. "
                 "Use ISO 8601 (2026-08-03T14:00:00Z), epoch seconds/milliseconds, or yyyyMMddHHmmssSSS.",
                 canon, (s != "") & ts.isna(), s)
            missing = int((s == "").sum())
            if missing:
                warnings.append(Issue("missing_timestamps",
                                      f"{missing:,} rows have no timestamp; they are excluded from time "
                                      "series and chronological validation.", canon, missing))
            cols[canon] = ts
        else:
            cols[canon] = s.where(s != "", None).astype("object")

    if errors:
        return res

    # ---- units
    for canon in list(cols):
        spec = FIELDS_BY_NAME[canon]
        if spec.is_price:
            cols[canon] = price_to_cpm(cols[canon], opts.price_unit)
        elif spec.is_money:
            cols[canon] = revenue_to_currency(cols[canon], opts.revenue_unit)

    # Unit plausibility: check the most informative price field present.
    price_fields = [c for c in ("clearing_price", "winning_bid_price", "highest_bid_price", "bid_price",
                                "existing_floor_price") if c in cols]
    positive = cols[price_fields[0]][cols[price_fields[0]] > 0] if price_fields else pd.Series(dtype=float)
    if not positive.empty:
        c = price_fields[0]
        med = float(positive.median())
        lo, hi = PLAUSIBLE_MEDIAN_CPM
        if not lo <= med <= hi:
            raw_median = med / (price_to_cpm(pd.Series([1.0]), opts.price_unit).iloc[0])
            alt = suggest_price_unit(raw_median)
            hint = f" Values look like '{alt.value}'." if alt and alt != opts.price_unit else ""
            warnings.append(Issue(
                "implausible_price_unit",
                f"With price unit '{PriceUnit(opts.price_unit).value}', the median {c} is {med:,.4f} CPM, "
                f"outside the typical {lo}–{hi} range.{hint} Check the declared unit.", c))

    # ---- currency
    currency = res.currency
    if "currency" in cols:
        codes = cols["currency"].dropna().str.upper().unique().tolist()
        if len(codes) > 1:
            errors.append(Issue("mixed_currency",
                                f"Found {len(codes)} currencies ({', '.join(sorted(codes)[:6])}). Prices in "
                                "different currencies cannot be combined without an FX conversion, which "
                                "this version does not perform. Split the file by currency.", "currency"))
            return res
        if codes:
            currency = codes[0]
    res.currency = currency

    # ---- drop invalid rows if requested
    keep = ~invalid_rows
    dropped = int(invalid_rows.sum())
    if dropped:
        cols = {k: v[keep] for k, v in cols.items()}
    res.dropped_rows = dropped
    if int(keep.sum()) == 0:
        errors.append(Issue("no_valid_rows", "No rows remain after removing invalid rows."))
        return res

    prov: dict[str, FieldProvenance] = {
        c: FieldProvenance(c, Provenance.OBSERVED, mapping[c]) for c in cols
    }
    frame = pd.DataFrame(cols)

    if g == Granularity.AGGREGATE:
        return _finish_aggregate(frame, prov, res, opts)
    if g == Granularity.BID:
        frame, bids = _rollup_bids(frame, prov, res, opts)
        if not res.ok:
            return res
        res.bids = bids
        res.below_floor_bids_censored = False
    return _finish_auctions(frame, prov, res, opts, from_bids=g == Granularity.BID)


def _rollup_bids(frame: pd.DataFrame, prov: dict[str, FieldProvenance], res: BuildResult,
                 opts: ImportOptions) -> tuple[pd.DataFrame, pd.DataFrame]:
    frame = frame[frame["event_id"].notna()]
    bids = frame[["event_id", "bid_price"] + (["bidder_id"] if "bidder_id" in frame else [])].copy()
    bids = bids[bids["bid_price"].notna()]
    attrs = [c for c in frame.columns if c in AUCTION_COLUMNS and c != "event_id"]
    grouped = frame.groupby("event_id", sort=False)
    auctions = grouped[attrs].first() if attrs else pd.DataFrame(index=grouped.size().index)
    # Attributes that vary within one auction indicate a mapping problem.
    for c in ("existing_floor_price", "placement_id", "event_timestamp"):
        if c in attrs:
            varying = int((grouped[c].nunique(dropna=True) > 1).sum())
            if varying:
                res.warnings.append(Issue("inconsistent_auction_attribute",
                                          f"{varying:,} auctions have more than one '{c}' across their bid "
                                          "rows; the first value was used.", c, varying))
    ranked = bids.sort_values(["event_id", "bid_price"], ascending=[True, False])
    ranked["rank"] = ranked.groupby("event_id").cumcount()
    top = ranked[ranked["rank"] == 0].set_index("event_id")["bid_price"]
    sec = ranked[ranked["rank"] == 1].set_index("event_id")["bid_price"]
    auctions["bid_count"] = bids.groupby("event_id").size().reindex(auctions.index).fillna(0).astype("int64")
    auctions["highest_bid_price"] = top.reindex(auctions.index)
    auctions["second_highest_bid_price"] = sec.reindex(auctions.index)
    rule = "Rolled up from bid-level rows."
    for c in ("bid_count", "highest_bid_price", "second_highest_bid_price"):
        prov[c] = FieldProvenance(c, Provenance.DERIVED, None, rule)
    prov.pop("bid_price", None)
    prov.pop("bidder_id", None)
    auctions = auctions.reset_index()
    res.info.append(Issue("bid_rollup", f"{len(bids):,} bids grouped into {len(auctions):,} auctions."))
    return auctions, bids.reset_index(drop=True)


def _finish_auctions(frame: pd.DataFrame, prov: dict[str, FieldProvenance], res: BuildResult,
                     opts: ImportOptions, from_bids: bool) -> BuildResult:
    at = AuctionType(opts.auction_type)
    n = len(frame)
    if "event_id" not in frame:
        frame["event_id"] = [f"row-{i:08d}" for i in range(n)]
        prov["event_id"] = FieldProvenance("event_id", Provenance.DERIVED, None, "Generated from row number.")
    elif not from_bids:
        dupes = int(frame["event_id"].duplicated().sum())
        if dupes:
            res.warnings.append(Issue("duplicate_event_id",
                                      f"{dupes:,} rows repeat an event_id. If each row is a bid, declare "
                                      "bid-level granularity instead.", "event_id", dupes))

    # Fill outcome
    if "auction_filled" not in frame:
        if from_bids and "existing_floor_price" in frame and at != AuctionType.UNKNOWN:
            frame["auction_filled"] = frame["highest_bid_price"].fillna(-np.inf) >= frame["existing_floor_price"]
            prov["auction_filled"] = FieldProvenance(
                "auction_filled", Provenance.DERIVED, None, "Highest bid ≥ existing floor (declared auction rules).")
        elif "clearing_price" in frame or "winning_bid_price" in frame:
            src = "clearing_price" if "clearing_price" in frame else "winning_bid_price"
            frame["auction_filled"] = frame[src].fillna(0) > 0
            prov["auction_filled"] = FieldProvenance(
                "auction_filled", Provenance.DERIVED, None, f"Filled when {src} is present and > 0.")
            res.warnings.append(Issue("derived_fill",
                                      f"Fill outcome derived from '{src}' being present. Confirm that unfilled "
                                      f"opportunities are included as rows with an empty {src}; otherwise fill "
                                      "rate will read near 100%.", "auction_filled"))
        elif "revenue" in frame:
            frame["auction_filled"] = frame["revenue"].fillna(0) > 0
            prov["auction_filled"] = FieldProvenance(
                "auction_filled", Provenance.DERIVED, None, "Filled when revenue > 0.")
            res.warnings.append(Issue("derived_fill", "Fill outcome derived from revenue > 0; impressions "
                                      "sold at zero revenue would be counted as unfilled.", "auction_filled"))
    else:
        missing = int(frame["auction_filled"].isna().sum())
        if missing:
            res.warnings.append(Issue("missing_outcome", f"{missing:,} rows have no fill outcome and are "
                                      "treated as unfilled.", "auction_filled", missing))
        frame["auction_filled"] = frame["auction_filled"].fillna(False).astype(bool)

    if "auction_filled" in frame:
        frame["auction_filled"] = frame["auction_filled"].astype(bool)
        filled = frame["auction_filled"]
    else:
        filled = None

    # Prices derived from bids
    if from_bids and filled is not None and at != AuctionType.UNKNOWN:
        if "clearing_price" not in frame and "existing_floor_price" in frame:
            if at == AuctionType.SECOND_PRICE:
                price = np.maximum(frame["second_highest_bid_price"].fillna(0), frame["existing_floor_price"])
                rule = "max(second-highest bid, floor) — declared second-price auction."
            else:
                price = frame["highest_bid_price"]
                rule = "Highest bid — declared first-price auction."
            frame["clearing_price"] = price.where(filled)
            prov["clearing_price"] = FieldProvenance("clearing_price", Provenance.DERIVED, None, rule)
        if "winning_bid_price" not in frame:
            frame["winning_bid_price"] = frame["highest_bid_price"].where(filled)
            prov["winning_bid_price"] = FieldProvenance("winning_bid_price", Provenance.DERIVED, None,
                                                        "Highest bid of filled auctions.")

    # Consistency checks (warnings: data is kept, but the user should know)
    if filled is not None:
        for c in ("clearing_price", "winning_bid_price"):
            if c in frame:
                miss = int((filled & frame[c].isna()).sum())
                if miss:
                    res.warnings.append(Issue("filled_without_price",
                                              f"{miss:,} filled auctions have no {c}.", c, miss))
        if "clearing_price" in frame and "existing_floor_price" in frame:
            below = int((filled & (frame["clearing_price"] < frame["existing_floor_price"] - 0.005)).sum())
            if below:
                res.warnings.append(Issue("price_below_floor",
                                          f"{below:,} filled auctions cleared below their floor. Floors may "
                                          "not apply to all demand (e.g. deals), or units differ.",
                                          "clearing_price", below))
    if "highest_bid_price" in frame and "second_highest_bid_price" in frame:
        bad = int((frame["second_highest_bid_price"] > frame["highest_bid_price"] + 1e-9).sum())
        if bad:
            res.errors.append(Issue("bid_order", f"{bad:,} rows have a second-highest bid above the highest "
                                    "bid. Check the column mapping.", "second_highest_bid_price", bad))
            return res
    if "clearing_price" in frame and "winning_bid_price" in frame:
        over = int((frame["clearing_price"] > frame["winning_bid_price"] + 0.005).sum())
        if over:
            res.warnings.append(Issue("price_above_bid", f"{over:,} auctions cleared above the winning bid.",
                                      "clearing_price", over))

    # Revenue
    if "revenue" in frame and "clearing_price" in frame and filled is not None:
        both = filled & frame["clearing_price"].gt(0) & frame["revenue"].gt(0)
        if both.sum() >= 20:
            ratio = float((frame.loc[both, "revenue"] * 1000 / frame.loc[both, "clearing_price"]).median())
            if ratio > 50 or ratio < 1 / 50:
                res.errors.append(Issue(
                    "unit_mismatch",
                    f"Revenue per impression is {ratio:,.4g}× the clearing price ÷ 1,000. Revenue and prices "
                    "are on different scales — check the declared price unit (CPM vs per-impression) and "
                    "revenue unit (currency vs micros/minor units).", "revenue"))
                return res
            if not 0.5 <= ratio <= 1.5:
                res.warnings.append(Issue("revenue_price_gap",
                                          f"Revenue per impression is {ratio:.2f}× the clearing price ÷ 1,000. "
                                          "Revenue may be net of fees; metrics use the revenue column as-is.",
                                          "revenue"))
    if "revenue" not in frame:
        if opts.derive_revenue_from_price and filled is not None and (
            "clearing_price" in frame or ("winning_bid_price" in frame and at == AuctionType.FIRST_PRICE)
        ):
            src = "clearing_price" if "clearing_price" in frame else "winning_bid_price"
            frame["revenue"] = np.where(filled, frame[src].fillna(0) / 1000.0, 0.0)
            prov["revenue"] = FieldProvenance("revenue", Provenance.DERIVED, None,
                                              f"{src} ÷ 1,000 per filled auction (explicitly requested at import).")
            res.info.append(Issue("derived_revenue", f"Revenue derived from {src} at your request."))
        else:
            res.info.append(Issue("no_revenue",
                                  "No revenue column. Revenue metrics are unavailable unless you enable "
                                  "'derive revenue from clearing price' and confirm the price unit."))

    if "clearing_price" in frame:
        res.price_basis = PriceBasis.CLEARING_PRICE
    elif "winning_bid_price" in frame:
        res.price_basis = PriceBasis.WINNING_BID

    # Are losing (below-floor) bids visible for unfilled auctions?
    if "highest_bid_price" in frame and filled is not None and not from_bids:
        unfilled = ~filled
        if "bid_count" in frame:
            unfilled &= frame["bid_count"].fillna(1) > 0
        if unfilled.sum() > 0:
            res.below_floor_bids_censored = bool(frame.loc[unfilled, "highest_bid_price"].isna().mean() > 0.5)
    elif not from_bids:
        res.below_floor_bids_censored = None

    if "bid_count" in frame:
        frame["bid_count"] = frame["bid_count"].astype("Int64")
    ordered = [c for c in AUCTION_COLUMNS if c in frame.columns]
    res.table = frame[ordered].reset_index(drop=True)
    res.provenance = _full_provenance(prov, Granularity.AUCTION)
    res.stored_granularity = Granularity.AUCTION
    res.valid_rows = len(res.table)
    return res


def _finish_aggregate(frame: pd.DataFrame, prov: dict[str, FieldProvenance], res: BuildResult,
                      opts: ImportOptions) -> BuildResult:
    if "impressions" in frame:
        over = frame["impressions"] > frame["opportunities"]
        if over.any():
            res.errors.append(Issue("impressions_exceed_opportunities",
                                    f"{int(over.sum()):,} rows report more impressions than opportunities.",
                                    "impressions", int(over.sum())))
            return res
    else:
        res.warnings.append(Issue("no_impressions", "No 'impressions' column: fill rate is unavailable.",
                                  "impressions"))
    zero = int((frame["opportunities"].fillna(0) == 0).sum())
    if zero:
        res.warnings.append(Issue("zero_opportunities", f"{zero:,} rows have zero opportunities.",
                                  "opportunities", zero))
    frame["opportunities"] = frame["opportunities"].fillna(0)
    if "revenue" in frame and "impressions" in frame:
        res.price_basis = PriceBasis.REVENUE_PER_IMPRESSION
    res.below_floor_bids_censored = None
    res.table = frame.reset_index(drop=True)
    res.provenance = _full_provenance(prov, Granularity.AGGREGATE)
    res.stored_granularity = Granularity.AGGREGATE
    res.valid_rows = len(res.table)
    return res


def _full_provenance(prov: dict[str, FieldProvenance], g: Granularity) -> list[FieldProvenance]:
    names = [f.name for f in fields_for(g) if f.name not in ("bid_price", "bidder_id")]
    return [prov.get(n, FieldProvenance(n, Provenance.ABSENT)) for n in names]


def preview_records(df: pd.DataFrame, n: int = PREVIEW_ROWS) -> list[dict[str, Any]]:
    head = df.head(n)
    return [{k: (None if v == "" else v) for k, v in row.items()} for row in head.to_dict(orient="records")]
