"""Cleaning + data-quality layer.

Turns a raw monday board DataFrame into a normalized one, while RECORDING every
correction it makes so the agent can honestly caveat its answers
("3 deals had no close date and were excluded from the Q3 total").

The transforms are intentionally generic because the exact mess in the data
isn't known at build time. They handle the common real-world problems:
  * junk null tokens ("N/A", "-", "none", "", "null")  -> real NaN
  * stray whitespace / doubled spaces
  * money/number columns written as "$1,200", "1.2M", "₹5000"  -> float
  * dates in many formats  -> pandas datetime (unparseable ones logged)
  * categorical columns with inconsistent casing/spelling  -> canonical form
    (canonical form is DERIVED from the data — the most common casing wins —
    rather than hardcoded, so we don't bake in wrong assumptions.)

Column roles (which column is a date vs money vs category) are inferred by name
+ content heuristics. See infer_roles(). Everything is overridable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import get_close_matches

import numpy as np
import pandas as pd
from dateutil import parser as dateparser

NULL_TOKENS = {"", "n/a", "na", "-", "--", "none", "null", "nil", "tbd", "?",
               "#n/a", "nan", "nat", "<na>"}
_MONEY_CHARS = re.compile(r"[^0-9.\-]")
_MULTISPACE = re.compile(r"\s+")


@dataclass
class DataQualityReport:
    """Accumulates human-readable notes about what was cleaned/dropped."""
    board: str
    total_rows: int = 0
    notes: list[str] = field(default_factory=list)
    # per-column null counts after cleaning
    null_counts: dict = field(default_factory=dict)

    def add(self, note: str) -> None:
        self.notes.append(note)

    def to_text(self) -> str:
        lines = [f"Data quality — {self.board} ({self.total_rows} rows):"]
        if not self.notes:
            lines.append("  • No issues detected.")
        for n in self.notes:
            lines.append(f"  • {n}")
        if self.null_counts:
            missing = {k: v for k, v in self.null_counts.items() if v}
            if missing:
                lines.append("  • Remaining missing values by column: " +
                             ", ".join(f"{k}={v}" for k, v in sorted(missing.items())))
        return "\n".join(lines)


# ---------- primitive cleaners ----------

def _clean_text(val):
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        return np.nan
    s = str(val).strip()
    s = _MULTISPACE.sub(" ", s)
    if s.lower() in NULL_TOKENS:
        return np.nan
    return s


def _parse_money(val):
    """'$1,200' -> 1200.0 ; '1.2M' -> 1200000.0 ; '' -> NaN."""
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        return np.nan
    s = str(val).strip().lower()
    if s in NULL_TOKENS:
        return np.nan
    mult = 1.0
    if s.endswith("k"):
        mult, s = 1_000.0, s[:-1]
    elif s.endswith("m"):
        mult, s = 1_000_000.0, s[:-1]
    elif s.endswith("b"):
        mult, s = 1_000_000_000.0, s[:-1]
    s = _MONEY_CHARS.sub("", s)
    if s in ("", "-", ".", "-."):
        return np.nan
    try:
        return float(s) * mult
    except ValueError:
        return np.nan


def _parse_date(val):
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        return pd.NaT
    s = str(val).strip()
    if s.lower() in NULL_TOKENS:
        return pd.NaT
    try:
        # dayfirst=False default; monday usually stores ISO for date columns.
        return pd.Timestamp(dateparser.parse(s, fuzzy=True))
    except (ValueError, OverflowError, TypeError):
        return pd.NaT


# ---------- role inference ----------

DATE_HINTS = ("date", "close", "created", "due", "start", "end", "timeline",
              "completed", "deadline")
MONEY_HINTS = ("value", "amount", "revenue", "price", "cost", "budget", "deal",
               "arr", "mrr", "$", "usd", "total")
CATEGORY_HINTS = ("sector", "industry", "stage", "status", "owner", "priority",
                  "region", "type", "segment", "source", "category")


def infer_roles(df: pd.DataFrame) -> dict:
    """Guess a role for each column: 'date' | 'money' | 'category' | 'text'.

    Uses the column name first, then falls back to sampling the content.
    """
    roles = {}
    for col in df.columns:
        if col in ("item_id",):
            roles[col] = "id"
            continue
        low = col.lower()
        sample = df[col].dropna().astype(str).head(30)

        if any(h in low for h in DATE_HINTS):
            roles[col] = "date"
        elif any(h in low for h in MONEY_HINTS):
            roles[col] = "money"
        elif any(h in low for h in CATEGORY_HINTS):
            roles[col] = "category"
        else:
            # content sniff: mostly-money-looking?
            if len(sample) and (sample.str.contains(r"[\$₹€£]").mean() > 0.3):
                roles[col] = "money"
            # low-cardinality short strings -> treat as category
            elif len(sample) and df[col].nunique(dropna=True) <= max(12, len(df) * 0.1):
                roles[col] = "category"
            else:
                roles[col] = "text"
    return roles


# ---------- categorical canonicalization ----------

def _canonicalize_categories(series: pd.Series, report: DataQualityReport,
                             col: str) -> pd.Series:
    """Collapse casing/spacing/near-duplicate spellings to a canonical label.

    Canonical = the most frequent spelling of each case-folded group. Near
    misses (edit-distance close) are folded into the nearest canonical label.
    """
    cleaned = series.map(_clean_text)
    non_null = cleaned.dropna()
    if non_null.empty:
        return cleaned

    # group by case-folded key, pick the most common original spelling
    folded = non_null.str.lower().str.strip()
    canon_by_key = (
        pd.DataFrame({"orig": non_null, "key": folded})
        .groupby("key")["orig"]
        .agg(lambda s: s.value_counts().index[0])
        .to_dict()
    )
    canon_labels = list(dict.fromkeys(canon_by_key.values()))

    collapsed = 0

    def map_value(v):
        nonlocal collapsed
        if pd.isna(v):
            return v
        key = str(v).lower().strip()
        if key in canon_by_key:
            out = canon_by_key[key]
        else:
            match = get_close_matches(str(v), canon_labels, n=1, cutoff=0.85)
            out = match[0] if match else str(v)
        if out != v:
            collapsed += 1
        return out

    result = cleaned.map(map_value)
    distinct_before = series.map(_clean_text).nunique(dropna=True)
    distinct_after = result.nunique(dropna=True)
    if distinct_before != distinct_after:
        report.add(
            f"'{col}': normalized {distinct_before} raw spellings into "
            f"{distinct_after} categories (e.g. casing/whitespace variants merged)."
        )
    return result


# ---------- top-level clean ----------

def clean_board(df: pd.DataFrame, *, board_label: str,
                role_overrides: dict | None = None):
    """Return (cleaned_df, DataQualityReport, roles)."""
    df = df.copy()
    report = DataQualityReport(board=board_label, total_rows=len(df))
    roles = infer_roles(df)
    if role_overrides:
        roles.update(role_overrides)

    # drop fully-empty columns (common with monday exports)
    empty_cols = [c for c in df.columns if df[c].map(_clean_text).isna().all()]
    if empty_cols:
        df = df.drop(columns=empty_cols)
        for c in empty_cols:
            roles.pop(c, None)
        report.add(f"Dropped {len(empty_cols)} entirely empty column(s): "
                   f"{', '.join(empty_cols)}.")

    # drop fully-empty rows
    before = len(df)
    df = df.dropna(how="all")
    if len(df) < before:
        report.add(f"Dropped {before - len(df)} completely empty row(s).")

    for col in list(df.columns):
        role = roles.get(col, "text")
        if role == "date":
            parsed = df[col].map(_parse_date)
            bad = df[col].notna() & parsed.isna() & \
                df[col].map(lambda v: str(v).strip().lower() not in NULL_TOKENS)
            n_bad = int(bad.sum())
            if n_bad:
                report.add(f"'{col}': {n_bad} value(s) couldn't be parsed as a "
                           f"date and were set to missing.")
            df[col] = parsed
        elif role == "money":
            df[col] = df[col].map(_parse_money)
        elif role == "category":
            df[col] = _canonicalize_categories(df[col], report, col)
        elif role != "id":
            df[col] = df[col].map(_clean_text)

    # duplicate detection (same name + same values, ignoring item_id)
    subset = [c for c in df.columns if c != "item_id"]
    dupes = int(df.duplicated(subset=subset).sum())
    if dupes:
        report.add(f"{dupes} row(s) look like exact duplicates (kept, not removed "
                   f"— flag for review).")

    report.null_counts = {c: int(df[c].isna().sum()) for c in df.columns}
    return df, report, roles
