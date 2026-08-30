"""Central configuration, read from environment variables.

Locally these come from a .env file (loaded in app.py via python-dotenv).
On Streamlit Community Cloud they come from the app's Secrets, which app.py
copies into os.environ at startup so this module stays deployment-agnostic.
"""
import os


def _get(name: str, default: str | None = None, required: bool = False) -> str | None:
    val = os.environ.get(name, default)
    if required and not val:
        raise RuntimeError(
            f"Missing required config '{name}'. Set it in your .env (local) "
            f"or in Streamlit Secrets (cloud)."
        )
    return val


# --- LLM (OpenRouter's OpenAI-compatible API) ---
OPENROUTER_API_KEY = _get("OPENROUTER_API_KEY")
# `openrouter/free` selects a currently available free model that supports the
# capabilities requested by this app, including tool calling.
LLM_MODEL = _get("LLM_MODEL", "openrouter/free")

# --- monday.com ---
MONDAY_API_TOKEN = _get("MONDAY_API_TOKEN")
MONDAY_API_URL = "https://api.monday.com/v2"
MONDAY_API_VERSION = _get("MONDAY_API_VERSION", "2024-10")

# Board IDs are read lazily (as strings) so the app can prompt for them in the
# sidebar if they aren't set in the environment.
DEALS_BOARD_ID = _get("MONDAY_DEALS_BOARD_ID")
WORK_ORDERS_BOARD_ID = _get("MONDAY_WORK_ORDERS_BOARD_ID")


def is_configured() -> bool:
    """True when the minimum needed to run is present."""
    return bool(OPENROUTER_API_KEY and MONDAY_API_TOKEN)
