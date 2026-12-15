from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from agent_framework import Agent, tool
from agent_framework.ollama import OllamaChatClient
from dotenv import load_dotenv

from analytics import QueryResult, describe_schema, run_read_only_query


load_dotenv()

MODEL_NAME = os.getenv("OLLAMA_MODEL", "llama3.2")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
os.environ.setdefault("OLLAMA_MODEL", MODEL_NAME)
os.environ.setdefault("OLLAMA_HOST", OLLAMA_HOST)
AGENT_INSTRUCTIONS = f"""You are a business analytics assistant. For every answerable business question, you must call run_sql before replying. Never answer from memory or general knowledge.

Rules:
- Inspect the available schema before choosing tables and columns.
- Generate one read-only SQLite SELECT query for each question. Never assume a column exists.
- Use orders.order_purchase_timestamp for purchase periods.
- The order data spans 2016-09-04 through 2018-10-17. Resolve relative periods against the data, not today's date; interpret "last quarter" as the latest fully completed calendar quarter available and state the dates used.
- Use SUM(payments.payment_value) only when clearly labeling it total customer payment; this includes freight where charged and is not audited net revenue.
- Use SUM(order_items.price) for merchandise item value, and do not add freight unless the question asks for it.
- The dataset has no customer segment, profit, cost, or margin field. If a question requires one, state that it cannot be answered from these data and do not substitute another dimension.
- For "why" questions, describe only measured differences in the query results. Correlation is not causation; say when the data cannot establish a cause.
- Do not invent values, sources, segments, business context, or causal explanations. If a query returns no rows or insufficient evidence, say so plainly.
- Keep the answer concise, state the metric and period, and describe the key values that support it.

{describe_schema()}
"""


@dataclass(frozen=True)
class AgentResult:
    answer: str
    evidence: QueryResult | None


class AgentConfigurationError(RuntimeError):
    pass


def _verified_result(response_text: str, evidence: list[QueryResult]) -> AgentResult:
    if not evidence:
        return AgentResult(
            answer=(
                "I couldn't verify an answer because no SQL evidence was returned. "
                "Try a simpler question about orders, payments, products, or customer states."
            ),
            evidence=None,
        )
    return AgentResult(answer=response_text.strip(), evidence=evidence[0])


def ensure_local_model_ready() -> None:
    try:
        with urlopen(f"{OLLAMA_HOST.rstrip('/')}/api/tags", timeout=2) as response:
            available_models = json.load(response).get("models", [])
    except (OSError, URLError, json.JSONDecodeError) as error:
        raise AgentConfigurationError(
            f"Ollama is not reachable at {OLLAMA_HOST}. Start Ollama, then run `ollama pull {MODEL_NAME}`."
        ) from error

    model_names = {model.get("name", "") for model in available_models}
    if MODEL_NAME not in model_names and f"{MODEL_NAME}:latest" not in model_names:
        raise AgentConfigurationError(
            f"Local model {MODEL_NAME} is not installed. Run `ollama pull {MODEL_NAME}`."
        )


def _unsupported_question(question: str) -> str | None:
    if re.search(r"\bsegments?\b", question, flags=re.IGNORECASE):
        return (
            "I can't rank customer segments from this dataset: it has no customer-segment "
            "field. I can compare available dimensions such as customer state, payment type, "
            "or product category instead."
        )
    return None


async def ask_agent(question: str, database_path: Path) -> AgentResult:
    if unsupported_answer := _unsupported_question(question):
        return AgentResult(answer=unsupported_answer, evidence=None)

    ensure_local_model_ready()

    evidence: list[QueryResult] = []

    @tool(
        name="run_sql",
        description=(
            "Run one read-only SQLite SELECT against the supplied commerce data. "
            "Pass the complete SQL query. Returns rows and exact SQL as JSON."
        ),
    )
    def run_sql(sql: str) -> str:
        """Execute a validated read-only query and return its rows as JSON."""
        if evidence:
            return '{"error":"Only one SQL query is allowed per user question."}'
        try:
            query_result = run_read_only_query(database_path, sql)
        except Exception as error:
            return f'{{"error":"Query rejected: {type(error).__name__}. Revise the SELECT using the supplied schema."}}'
        evidence.append(query_result)
        return query_result.as_json()

    agent = Agent(
        client=OllamaChatClient(host=OLLAMA_HOST, model=MODEL_NAME),
        name="BusinessAnalyticsCopilot",
        instructions=AGENT_INSTRUCTIONS,
        tools=[run_sql],
    )
    response = await agent.run(question)
    return _verified_result(response.text, evidence)


def ask_agent_sync(question: str, database_path: Path) -> AgentResult:
    return asyncio.run(ask_agent(question, database_path))