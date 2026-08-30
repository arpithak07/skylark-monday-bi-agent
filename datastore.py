"""Loads both boards from monday.com, cleans them, and holds them in memory.

One DataStore instance = one refreshed snapshot of the two boards. The Streamlit
app caches this in session state and offers a "Refresh" button. This is how we
satisfy "query monday.com dynamically, don't hardcode CSV": the data always
comes from a live API pull, we just cache the pull for the session.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

import config
import cleaning
from monday_client import fetch_board, MondayAPIError


@dataclass
class Board:
    label: str          # "deals" | "work_orders"
    display_name: str   # monday board name
    df: pd.DataFrame
    report: cleaning.DataQualityReport
    roles: dict


class DataStore:
    def __init__(self):
        self.boards: dict[str, Board] = {}
        self.errors: list[str] = []

    def load(self, deals_board_id: str, work_orders_board_id: str) -> "DataStore":
        specs = [("deals", deals_board_id), ("work_orders", work_orders_board_id)]
        for label, bid in specs:
            if not bid:
                self.errors.append(f"No board ID configured for '{label}'.")
                continue
            try:
                raw = fetch_board(bid)
                display = raw.attrs.get("board_name", label)
                df, report, roles = cleaning.clean_board(raw, board_label=display)
                self.boards[label] = Board(label, display, df, report, roles)
            except MondayAPIError as exc:
                self.errors.append(f"Could not load '{label}' board: {exc}")
        return self

    # --- convenience accessors used by the tools layer ---
    def get(self, label: str) -> Board | None:
        return self.boards.get(label)

    def available(self) -> list[str]:
        return list(self.boards.keys())

    def quality_text(self) -> str:
        return "\n\n".join(b.report.to_text() for b in self.boards.values()) or \
            "No boards loaded."
