"""Tools the LLM agent can call against the cleaned in-memory data.

Kept deliberately small and composable:
  * describe_data      — schema, roles, distinct categories, date/number ranges,
                         and the data-quality report. The agent calls this first
                         to learn what exists.
  * list_distinct      — exact distinct values of a column, so the agent can map
                         a fuzzy user term ("energy") to the real label(s).
  * query              — filter + optional group-by aggregation over one board.

We expose curated tools rather than arbitrary code execution: safer, easier to
reason about, and enough to answer the great majority of founder-level BI
questions. The trade-off (less open-ended flexibility) is noted in the Decision
Log.
"""
from __future__ import annotations

import json
import numpy as np
import pandas as pd

from datastore import DataStore


# ---------------- schema exposed to the LLM ----------------

TOOL_SCHEMAS = [
    {
        "name": "describe_data",
        "description": (
            "Return the structure of both boards: column names, inferred role "
            "(date/money/category/text), row counts, distinct values for "
            "category columns, min/max for date & money columns, and the data-"
            "quality report (what was cleaned or is missing). ALWAYS call this "
            "first before answering a data question."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_distinct",
        "description": (
            "List the distinct non-null values of a single column on a board. "
            "Use it to map a user's informal term to the exact stored label "
            "before filtering (e.g. user says 'energy', column stores 'Energy & "
            "Utilities')."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "board": {"type": "string", "enum": ["deals", "work_orders"]},
                "column": {"type": "string"},
            },
            "required": ["board", "column"],
        },
    },
    {
        "name": "query",
        "description": (
            "Filter and (optionally) aggregate one board. Returns either matching "
            "rows or a grouped aggregation. Use ISO dates (YYYY-MM-DD) for date "
            "filters. If group_by is given, provide metric+agg."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "board": {"type": "string", "enum": ["deals", "work_orders"]},
                "filters": {
                    "type": "array",
                    "description": "AND-combined filters.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "op": {
                                "type": "string",
                                "enum": ["eq", "neq", "contains", "gt", "gte",
                                         "lt", "lte", "in"],
                            },
                            "value": {
                                "description": "Scalar, or list for 'in'.",
                            },
                        },
                        "required": ["column", "op", "value"],
                    },
                },
                "group_by": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Column(s) to group by. Omit for row-level results.",
                },
                "metric": {
                    "type": "string",
                    "description": "Column to aggregate (required if group_by set, "
                                   "unless agg is 'count').",
                },
                "agg": {
                    "type": "string",
                    "enum": ["sum", "mean", "min", "max", "count"],
                },
                "columns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "For row-level results, which columns to return.",
                },
                "sort_desc": {"type": "boolean"},
                "limit": {"type": "integer", "description": "Default 50."},
            },
            "required": ["board"],
        },
    },
]


def openai_tool_schemas() -> list[dict]:
    """Expose the provider-neutral schemas in OpenAI/OpenRouter format."""
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["input_schema"],
            },
        }
        for tool in TOOL_SCHEMAS
    ]


# ---------------- helpers ----------------

def _jsonify(obj):
    """Make pandas/NumPy output JSON-serializable."""
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return None if np.isnan(obj) else float(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return None if pd.isna(obj) else obj.date().isoformat()
    if obj is pd.NaT or (isinstance(obj, float) and pd.isna(obj)):
        return None
    return obj


def _records(df: pd.DataFrame) -> list[dict]:
    out = []
    for _, row in df.iterrows():
        out.append({k: _jsonify(v) for k, v in row.items()})
    return out


def _resolve_column(df: pd.DataFrame, name: str) -> str | None:
    if name in df.columns:
        return name
    low = {c.lower(): c for c in df.columns}
    return low.get(name.lower())


def _coerce(series: pd.Series, value):
    """Coerce the comparison value to match the column dtype where possible."""
    if pd.api.types.is_datetime64_any_dtype(series):
        try:
            return pd.Timestamp(value)
        except Exception:
            return value
    if pd.api.types.is_numeric_dtype(series):
        try:
            return float(value)
        except (TypeError, ValueError):
            return value
    return value


def _apply_filter(df: pd.DataFrame, f: dict) -> pd.DataFrame:
    col = _resolve_column(df, f["column"])
    if col is None:
        raise ValueError(f"Unknown column '{f['column']}'. Available: "
                         f"{list(df.columns)}")
    op, raw = f["op"], f["value"]
    s = df[col]

    if op == "contains":
        return df[s.astype(str).str.contains(str(raw), case=False, na=False)]
    if op == "in":
        vals = raw if isinstance(raw, list) else [raw]
        vals_l = [str(v).lower() for v in vals]
        return df[s.astype(str).str.lower().isin(vals_l)]

    val = _coerce(s, raw)
    if op == "eq":
        if pd.api.types.is_object_dtype(s):
            return df[s.astype(str).str.lower() == str(raw).lower()]
        return df[s == val]
    if op == "neq":
        return df[s != val]
    if op == "gt":
        return df[s > val]
    if op == "gte":
        return df[s >= val]
    if op == "lt":
        return df[s < val]
    if op == "lte":
        return df[s <= val]
    raise ValueError(f"Unsupported op '{op}'.")


# ---------------- tool implementations ----------------

def describe_data(store: DataStore) -> str:
    out = {}
    for label in store.available():
        b = store.get(label)
        df, roles = b.df, b.roles
        cols = {}
        for c in df.columns:
            role = roles.get(c, "text")
            info = {"role": role}
            if role == "category":
                vals = df[c].dropna().unique().tolist()
                info["distinct_values"] = vals[:40]
                info["n_distinct"] = int(df[c].nunique(dropna=True))
            elif role == "date":
                info["min"] = _jsonify(df[c].min())
                info["max"] = _jsonify(df[c].max())
            elif role == "money":
                info["min"] = _jsonify(df[c].min())
                info["max"] = _jsonify(df[c].max())
                info["sum"] = _jsonify(df[c].sum())
            cols[c] = info
        out[label] = {
            "board_name": b.display_name,
            "row_count": len(df),
            "columns": cols,
            "data_quality": b.report.to_text(),
        }
    return json.dumps(out, indent=2, default=str)


def list_distinct(store: DataStore, board: str, column: str) -> str:
    b = store.get(board)
    if not b:
        return json.dumps({"error": f"Board '{board}' not loaded."})
    col = _resolve_column(b.df, column)
    if col is None:
        return json.dumps({"error": f"Unknown column '{column}'.",
                           "available_columns": list(b.df.columns)})
    vals = sorted(b.df[col].dropna().astype(str).unique().tolist())
    return json.dumps({"board": board, "column": col,
                       "n_distinct": len(vals), "values": vals[:200]})


def query(store: DataStore, board: str, filters=None, group_by=None,
          metric=None, agg=None, columns=None, sort_desc=True, limit=50) -> str:
    b = store.get(board)
    if not b:
        return json.dumps({"error": f"Board '{board}' not loaded."})
    df = b.df

    try:
        for f in (filters or []):
            df = _apply_filter(df, f)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    matched = len(df)

    # aggregation path
    if group_by:
        gb = [_resolve_column(df, g) or g for g in group_by]
        missing = [g for g in gb if g not in df.columns]
        if missing:
            return json.dumps({"error": f"Unknown group_by column(s): {missing}"})
        agg = agg or "sum"
        try:
            if agg == "count":
                res = df.groupby(gb, dropna=False).size().reset_index(name="count")
                sort_col = "count"
            else:
                mcol = _resolve_column(df, metric) if metric else None
                if not mcol:
                    return json.dumps({"error": "metric column required for this agg."})
                res = getattr(df.groupby(gb, dropna=False)[mcol], agg)().reset_index()
                sort_col = mcol
            res = res.sort_values(sort_col, ascending=not sort_desc)
            return json.dumps({
                "board": board, "matched_rows": matched,
                "group_by": gb, "agg": agg, "metric": metric,
                "results": _records(res.head(limit or 50)),
            }, default=str)
        except Exception as exc:  # noqa: BLE001 - surface to the LLM
            return json.dumps({"error": f"Aggregation failed: {exc}"})

    # row-level path
    if columns:
        keep = [_resolve_column(df, c) or c for c in columns]
        keep = [c for c in keep if c in df.columns]
        if keep:
            df = df[keep]
    return json.dumps({
        "board": board, "matched_rows": matched,
        "returned": min(matched, limit or 50),
        "rows": _records(df.head(limit or 50)),
    }, default=str)


# dispatch table used by the agent loop
def run_tool(name: str, store: DataStore, **kwargs) -> str:
    if name == "describe_data":
        return describe_data(store)
    if name == "list_distinct":
        return list_distinct(store, **kwargs)
    if name == "query":
        return query(store, **kwargs)
    return json.dumps({"error": f"Unknown tool '{name}'."})
