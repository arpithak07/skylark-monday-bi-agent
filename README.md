# monday.com Business Intelligence Agent

A Streamlit-based BI assistant that answers business questions from two live
monday.com boards:

- **Deals**: sales pipeline and revenue opportunities
- **Work Orders**: delivery, execution, due dates, and project health

The app pulls data from monday.com in real time, cleans and normalizes it, then
uses an OpenRouter-powered LLM agent to answer questions through a small set of
read-only analysis tools.

Example questions:

- "How is our sales pipeline looking this quarter?"
- "What is our total won revenue by sector?"
- "Which work orders are overdue or at risk?"
- "Draft a leadership update on pipeline and delivery health."

## Current Local Configuration

This project reads local secrets from `.env`. The required variables are:

```env
OPENROUTER_API_KEY=your-openrouter-api-key
LLM_MODEL=openrouter/free

MONDAY_API_TOKEN=your-monday-api-token
MONDAY_DEALS_BOARD_ID=5030971266
MONDAY_WORK_ORDERS_BOARD_ID=5030971250
MONDAY_API_VERSION=2024-10
```

Do not commit `.env`. It is ignored by `.gitignore`. Use `.env.example` as the
safe template.

## Quick Start On Windows

From the project folder:

```powershell
cd C:\Users\arpit\Downloads\monday-bi-agent
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Then open:

```text
http://localhost:8501
```

If port `8501` is already busy, run:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8502
```

Then open:

```text
http://localhost:8502
```

## Fresh Setup

If you are setting this project up on a new machine:

```powershell
cd C:\Users\arpit\Downloads\monday-bi-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and fill in your real API keys and board IDs.

Run the app:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## Using The App

1. Open the Streamlit URL in your browser.
2. Confirm the board IDs in the sidebar.
3. Click **Test connection**.
4. Click **Load / Refresh** to pull the latest monday.com data.
5. Ask a question in the chat box.

The app does not write to monday.com. It only reads board data.

## monday.com Configuration

1. Create or open your monday.com workspace.
2. Create/import two boards:
   - Deals
   - Work Orders
3. Get your monday API token from:
   - Avatar/profile menu
   - Developers
   - My access tokens
4. Get each board ID from the board URL.

Example:

```text
https://your-team.monday.com/boards/5030971266
```

The board ID is:

```text
5030971266
```

Add the monday.com values to `.env`:

```env
MONDAY_API_TOKEN=your-monday-api-token
MONDAY_DEALS_BOARD_ID=5030971266
MONDAY_WORK_ORDERS_BOARD_ID=5030971250
MONDAY_API_VERSION=2024-10
```

Important:

- Use only the numeric board ID, not the full board URL.
- The API token must have access to both monday.com boards.
- The app uses the monday.com GraphQL API v2 in read-only mode.

## OpenRouter Setup

1. Create an OpenRouter account.
2. Generate an API key.
3. Add it to `.env` as `OPENROUTER_API_KEY`.
4. Keep `LLM_MODEL=openrouter/free` for the default free model route, or replace
   it with a specific OpenRouter model if needed.

## Architecture Overview

```text
                    +------------------------------+
                    |        Streamlit UI           |   app.py
                    |   chat + sidebar + traces     |
                    +---------------+--------------+
                                    |
                                    v
                    +---------------+--------------+
                    |        Agent loop             |   agent.py
                    |   OpenRouter tool calling     |
                    +---------------+--------------+
                                    |
                   calls read-only analysis tools
                                    |
              +---------------------+---------------------+
              v                     v                     v
      describe_data           list_distinct             query        tools.py
              +---------------------+---------------------+
                                    |
                                    v
                    +---------------+--------------+
                    |   In-memory cleaned data      |   datastore.py
                    +---------------+--------------+
                                    |
                                    v
                    +---------------+--------------+
                    |   Cleaning + quality layer     |   cleaning.py
                    +---------------+--------------+
                                    |
                                    v
                    +---------------+--------------+
                    |   monday GraphQL client        |   monday_client.py
                    +---------------+--------------+
                                    |
                                    v
                            monday.com API v2
```

## Project Files

| File | Purpose |
| --- | --- |
| `app.py` | Streamlit UI, sidebar config, chat flow, and session state |
| `agent.py` | LLM agent loop using OpenRouter's OpenAI-compatible API |
| `tools.py` | Read-only tools the LLM can call over the cleaned data |
| `datastore.py` | Fetches both boards and caches the current data snapshot |
| `cleaning.py` | Normalizes values, dates, currency, categories, and missing data |
| `monday_client.py` | Read-only monday.com GraphQL client with pagination and retries |
| `config.py` | Central environment-variable configuration |
| `.env` | Local secrets and board IDs, not committed |
| `.env.example` | Safe template for required environment variables |

## Data Cleaning

The cleaning layer handles:

- Empty values and common null tokens such as `N/A`, `none`, `null`, and `-`
- Currency values such as `$1,200`, `1.2M`, and `5000`
- Mixed date formats
- Inconsistent category capitalization
- Empty rows and columns
- Likely duplicate records

The agent uses the cleaned data and data-quality notes when answering, so it can
explain caveats such as missing close dates or incomplete revenue fields.

## Troubleshooting

### `streamlit` is not recognized

Use the virtual environment command instead:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

### `No module named streamlit`

Install dependencies into the project virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### monday API connection fails with `WinError 10013`

This usually means the Streamlit process was started without network permission
inside a restricted environment. Restart Streamlit with network access enabled,
or run it from a normal local terminal:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8502
```

Then use:

```text
http://localhost:8502
```

### Board connection fails

Check:

- `MONDAY_API_TOKEN` is valid and not expired.
- The token has access to both boards.
- `MONDAY_DEALS_BOARD_ID` and `MONDAY_WORK_ORDERS_BOARD_ID` contain only numbers,
  not full URLs.
- `MONDAY_API_VERSION` is supported by monday.com.

## Deployment To Streamlit Community Cloud

1. Push the project to GitHub.
2. Go to `https://share.streamlit.io`.
3. Connect the GitHub repository.
4. Set the main file to `app.py`.
5. Add these values in **Settings -> Secrets**:

```toml
OPENROUTER_API_KEY = "sk-or-v1-..."
LLM_MODEL = "openrouter/free"
MONDAY_API_TOKEN = "your-monday-token"
MONDAY_DEALS_BOARD_ID = "5030971266"
MONDAY_WORK_ORDERS_BOARD_ID = "5030971250"
MONDAY_API_VERSION = "2024-10"
```

6. Deploy the app and share the public Streamlit URL.

## Tech Stack

- Python
- Streamlit
- pandas
- monday.com GraphQL API v2
- OpenRouter
- OpenAI-compatible Python client
- python-dotenv

## Notes

- The app is intentionally read-only against monday.com.
- Data is pulled live and cached only for the current Streamlit session.
- Click **Load / Refresh** whenever you want the latest board data.
- If monday deprecates API version `2024-10`, update `MONDAY_API_VERSION`.
