# Business Analytics Copilot

A local Streamlit app that answers natural-language questions over the Olist CSVs with a Microsoft Agent Framework agent, read-only SQLite, and Plotly charts. It displays the generated SQL and the exact returned rows alongside each supported answer. Model inference runs locally through Ollama

## Run locally

Requirements: Python 3.11+ and [Ollama](https://ollama.com/) installed locally.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Ollama must be running on `http://localhost:11434`, with `llama3.2` downloaded (`ollama pull llama3.2` if needed). Change `OLLAMA_MODEL` in `.env` to use another local tool-calling model. Then run:

```bash
streamlit run app.py
```

The app loads the supported CSVs from `archive/` into a local SQLite cache on first use. The geolocation file is intentionally excluded because it is not needed for the available business questions. The question, generated SQL, and result rows stay on this machine.

## Guardrails

- The database connection is read-only, with an SQLite authorizer that limits access to the included tables and safe aggregate/string/date functions.
- Only one `SELECT`/`WITH` query is allowed per question; execution is time-bounded and results are capped at 300 rows.
- The app refuses customer-segment questions because the source data has no segment field.
- `payment_value` is labeled as customer payment, not audited net revenue. Explanations describe measured differences, not causation.
- Every answer with query evidence exposes the SQL and result rows used to produce its chart.

Run the focused safety tests with:

```bash
python -m unittest test_analytics.py
```