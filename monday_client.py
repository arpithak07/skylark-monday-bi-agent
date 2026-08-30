"""Thin, read-only client for the monday.com GraphQL API (v2).

Responsibilities:
  * Authenticate with a personal API token.
  * Fetch a board's columns + all items, handling cursor pagination.
  * Return a flat pandas DataFrame (one row per item, one column per monday
    column) using the human-readable `text` of each cell.

Design notes:
  * We read the `text` field of each column value (what a human sees in the UI).
    monday also exposes a raw JSON `value`; `text` is the pragmatic choice for
    BI and the cleaning layer re-parses dates/numbers from it anyway.
  * Errors from the API are surfaced as MondayAPIError so the UI can show a
    friendly message instead of crashing.
"""
from __future__ import annotations

import re
import time
import requests
import pandas as pd

import config


class MondayAPIError(RuntimeError):
    """Raised when the monday.com API returns an error or is unreachable."""


_ITEMS_QUERY = """
query ($boardId: [ID!], $limit: Int!) {
  boards(ids: $boardId) {
    id
    name
    columns { id title type }
    items_page(limit: $limit) {
      cursor
      items {
        id
        name
        column_values { id text column { title } }
      }
    }
  }
}
"""

_NEXT_PAGE_QUERY = """
query ($cursor: String!, $limit: Int!) {
  next_items_page(cursor: $cursor, limit: $limit) {
    cursor
    items {
      id
      name
      column_values { id text column { title } }
    }
  }
}
"""


def _headers() -> dict:
    if not config.MONDAY_API_TOKEN:
        raise MondayAPIError("MONDAY_API_TOKEN is not set.")
    return {
        "Authorization": config.MONDAY_API_TOKEN,
        "Content-Type": "application/json",
        "API-Version": config.MONDAY_API_VERSION,
    }


def _post(query: str, variables: dict, *, retries: int = 3) -> dict:
    """POST a GraphQL query with basic retry on transient failures."""
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.post(
                config.MONDAY_API_URL,
                json={"query": query, "variables": variables},
                headers=_headers(),
                timeout=30,
            )
        except requests.RequestException as exc:  # network-level failure
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
            continue

        # monday returns 200 even for some errors; also handle rate limiting.
        if resp.status_code == 429:
            time.sleep(2 * (attempt + 1))
            last_err = MondayAPIError("Rate limited by monday.com (429).")
            continue
        if resp.status_code >= 500:
            time.sleep(1.5 * (attempt + 1))
            last_err = MondayAPIError(f"monday.com server error {resp.status_code}.")
            continue
        if resp.status_code != 200:
            raise MondayAPIError(
                f"monday.com returned HTTP {resp.status_code}: {resp.text[:300]}"
            )

        payload = resp.json()
        if "errors" in payload and payload["errors"]:
            msg = "; ".join(e.get("message", str(e)) for e in payload["errors"])
            raise MondayAPIError(f"GraphQL error: {msg}")
        return payload["data"]

    raise MondayAPIError(f"Failed after {retries} attempts: {last_err}")


def _items_to_rows(items: list[dict]) -> list[dict]:
    rows = []
    for it in items:
        row = {"item_id": it["id"], "name": it.get("name")}
        for cv in it.get("column_values", []):
            title = (cv.get("column") or {}).get("title") or cv.get("id")
            row[title] = cv.get("text")
        rows.append(row)
    return rows


def _normalize_board_id(value: str) -> str:
    """Accept a numeric monday board ID or the full board URL from the browser."""
    raw = str(value).strip()
    match = re.search(r"/boards/(\d+)", raw)
    return match.group(1) if match else raw


def fetch_board(board_id: str, *, page_size: int = 200) -> pd.DataFrame:
    """Fetch every item on a board as a raw (uncleaned) DataFrame.

    Raises MondayAPIError on failure. The DataFrame carries a `.attrs['board_name']`
    with the board's display name for nicer messaging downstream.
    """
    board_id = _normalize_board_id(board_id)
    if not board_id:
        raise MondayAPIError("No board ID provided.")

    data = _post(_ITEMS_QUERY, {"boardId": [str(board_id)], "limit": page_size})
    boards = data.get("boards") or []
    if not boards:
        raise MondayAPIError(
            f"Board {board_id} not found (check the ID and that your token can see it)."
        )
    board = boards[0]
    board_name = board.get("name", f"board {board_id}")

    page = board["items_page"]
    all_items = list(page["items"])
    cursor = page.get("cursor")

    # Follow the cursor until monday stops returning one.
    while cursor:
        nxt = _post(_NEXT_PAGE_QUERY, {"cursor": cursor, "limit": page_size})
        np = nxt["next_items_page"]
        all_items.extend(np["items"])
        cursor = np.get("cursor")

    df = pd.DataFrame(_items_to_rows(all_items))
    df.attrs["board_name"] = board_name
    df.attrs["board_id"] = str(board_id)
    return df


def test_connection() -> str:
    """Cheap call to verify the token works. Returns the account name."""
    data = _post("query { me { name email } }", {})
    me = data.get("me") or {}
    return me.get("name") or me.get("email") or "unknown account"
