# Decision Log

> **⚠️ Read before submitting.** This is a working draft. The technical
> trade-offs below follow from the code and are accurate, but the parts marked
> **[YOUR CALL]** are the judgment the evaluators are actually grading — rewrite
> those in your own words and make sure they match what you actually observed in
> the real data. Keep the final version to ~2 pages.

## 1. Key assumptions
- **Two boards, fixed roles.** The Deals board is the sales pipeline; the Work
  Orders board is project execution. The agent references them by the logical
  labels `deals` and `work_orders`.
- **Read-only.** Per the brief, the agent only reads. It never mutates boards.
- **"This quarter" = calendar quarter** based on the relevant date column, unless
  the user specifies otherwise; the agent states the window it used.
  **[YOUR CALL — confirm this matches how the business thinks about quarters,
  e.g. fiscal year.]**
- **Revenue / deal value** is taken from the money-typed column on the Deals
  board; "won" is determined from the stage/status column's values.
  **[YOUR CALL — after importing, note the ACTUAL column names and the exact
  stage label(s) that mean "won" here, e.g. "Closed Won".]**
- **Missing data is excluded, never imputed.** A deal with no value isn't counted
  as ₹0 in revenue totals; the agent says how many rows it excluded.
  **[YOUR CALL — state any place you found where a null clearly meant zero and you
  chose to treat it differently.]**
- **Canonical category = most frequent spelling** in the data (casing/whitespace
  variants merged automatically). **[YOUR CALL — call out any specific messy
  values you saw, e.g. "'Energy', 'energy', 'Energy & Utilities' were treated
  as..." — this is strong evidence you engaged with the real data.]**

## 2. Trade-offs and why
- **Streamlit + Streamlit Community Cloud** over a custom React/FastAPI app.
  *Why:* a testable public link with a chat UI in minutes, no infra, within a
  6-hour budget. *Cost:* less control over UX and auth than a bespoke frontend.
- **Live API pull cached per session** over a database/ETL pipeline.
  *Why:* satisfies "query monday dynamically, don't hardcode CSV" while keeping
  analysis fast and simple; a manual **Refresh** re-pulls. *Cost:* not real-time
  between refreshes; fine for a BI assistant, not for a live dashboard.
- **Curated read-only tools** (`describe_data`, `list_distinct`, `query`) over a
  code-execution / text-to-SQL agent. *Why:* safer, predictable, easy to reason
  about and debug; enough for the great majority of founder questions. *Cost:*
  very open-ended asks can't be expressed as a single tool call and may need a
  clarifying follow-up.
- **Generic, data-derived cleaning** over rules hardcoded to specific columns.
  *Why:* robust to the exact mess without over-fitting, and it doesn't bake in
  wrong assumptions about column names I couldn't see up front. *Cost:* heuristic
  role inference can occasionally misclassify a column (overridable).
- **OpenRouter's free-model router with tool use** as the reasoning engine.
  *Why:* it automatically selects an available free model that supports the
  tool-calling capability this agent needs, while retaining an OpenAI-compatible
  API. *Cost:* free-model availability and response quality can vary.

## 3. How I interpreted "help prepare data for leadership updates"
**[YOUR CALL — this is explicitly graded; make the interpretation yours.]**
My interpretation: the agent can, on request, produce a concise
**leadership-ready summary** — pipeline health by stage/sector, won revenue this
period vs context, notable risks (stalled deals, overdue work orders), and an
explicit **data-quality caveat line** so leadership isn't misled by gaps. The
system prompt instructs the agent to lead with the headline number, add 1–3
insights, and always surface caveats — which is exactly the shape of a leadership
update. A user can trigger it with e.g. *"Draft a leadership update on pipeline
health."*
*(Possible extensions you might mention: a fixed weekly template, export to
slides/email, period-over-period deltas.)*

## 4. What I'd do differently with more time
- **Cross-board joins on a shared key** (e.g. deal ↔ resulting work order) to
  answer questions like win-to-delivery cycle time.
- **Period-over-period comparisons** (this quarter vs last) as a first-class tool.
- **Schema/role config file** instead of pure inference, plus a small UI to
  correct a misclassified column.
- **Caching + incremental refresh** and basic auth on the hosted app.
- **An eval set** of ~15 founder questions with expected answers to guard against
  regressions.
- **[YOUR CALL — add 1–2 things you personally hit or wanted.]**
