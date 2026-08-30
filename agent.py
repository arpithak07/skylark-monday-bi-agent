"""OpenRouter tool-calling loop over the tools in tools.py.

OpenRouter implements the OpenAI Chat Completions API, so the agent uses the
official OpenAI Python client pointed at OpenRouter's API endpoint.
"""
from __future__ import annotations

import json

from openai import OpenAI

import config
import tools
from datastore import DataStore

SYSTEM_PROMPT = """\
You are a business-intelligence agent for a company's founders and executives.
You answer questions using data from two monday.com boards: a DEALS board (sales
pipeline) and a WORK_ORDERS board (project execution). You reach this data ONLY
through the provided tools — never invent numbers.

How to work:
1. Call describe_data first to learn the real columns, roles, categories, and
   the data-quality report. Do not assume column names.
2. When the user uses an informal term (a sector, a stage, a name), use
   list_distinct to map it to the exact stored label(s) before filtering.
3. Use query to filter and aggregate. Combine both boards when a question spans
   pipeline and delivery.
4. Interpret founder-level questions generously but state the assumptions you
   made (e.g. how you defined "this quarter", which column you treated as
   revenue). If a question is genuinely ambiguous in a way that changes the
   answer, ask ONE concise clarifying question instead of guessing.

Answering style:
- Lead with the direct answer / number, then 1-3 sentences of insight or
  context (trend, concentration, risk) — not just raw figures.
- ALWAYS surface relevant data-quality caveats from the report when they affect
  the answer (e.g. "excludes 4 deals with no close date"). Be honest about
  incompleteness rather than implying false precision.
- Format currency and dates readably. Keep it concise and skimmable.
"""

MAX_TURNS = 8


def _client() -> OpenAI:
    if not config.OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is not set.")
    return OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=config.OPENROUTER_API_KEY,
        default_headers={"X-Title": "monday.com BI Agent"},
    )


def run_agent(store: DataStore, history: list[dict], user_message: str,
              on_tool=None) -> tuple[str, list[dict]]:
    """Run one user turn to completion using OpenRouter function calling."""
    client = _client()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *history,
        {"role": "user", "content": user_message},
    ]

    for _ in range(MAX_TURNS):
        response = client.chat.completions.create(
            model=config.LLM_MODEL,
            messages=messages,
            tools=tools.openai_tool_schemas(),
            tool_choice="auto",
            max_tokens=1500,
        )
        message = response.choices[0].message
        # Retain the OpenAI-format assistant message for the next request.
        messages.append(message.model_dump(exclude_none=True))

        if not message.tool_calls:
            text = (message.content or "").strip()
            return text or "(no answer)", messages[1:]

        for call in message.tool_calls:
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = {}
                result = '{"error": "tool arguments were not valid JSON"}'
            else:
                if on_tool:
                    on_tool(call.function.name, arguments)
                try:
                    result = tools.run_tool(call.function.name, store, **arguments)
                except Exception as exc:  # noqa: BLE001
                    result = f'{{"error": "tool crashed: {exc}"}}'
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": result,
            })

    return ("I wasn't able to finish reasoning about that within the step limit. "
            "Try narrowing the question."), messages[1:]
