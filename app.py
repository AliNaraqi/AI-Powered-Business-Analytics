from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from agent import AgentConfigurationError, ask_agent_sync, ensure_local_model_ready
from analytics import describe_schema, initialize_database, run_read_only_query


ROOT = Path(__file__).resolve().parent
DATA_DIRECTORY = ROOT / "archive"
DATABASE_PATH = ROOT / ".analytics_cache" / "olist.sqlite"
QUICK_QUESTIONS = [
    ("Payments", "How did monthly customer payments change over time?"),
    ("Categories", "Which product categories had the highest merchandise value?"),
    ("States", "Which Brazilian states had the most orders?"),
    ("Segments", "Which customer segment generated the most revenue last quarter, and why?"),
]

load_dotenv()
st.set_page_config(page_title="Business Analytics Copilot", page_icon="▥", layout="wide")
st.markdown(
    """
    <style>
    :root {
        --ink: #182622;
        --muted: #43534c;
        --paper: #f5f7f3;
        --line: #d9e1da;
        --green: #176f59;
        --orange: #d28a3d;
    }
    body, [data-testid="stAppViewContainer"], [data-testid="stMain"], .stApp {
        background-color: var(--paper) !important;
        color: var(--ink) !important;
    }
    [data-testid="stHeader"] { background-color: var(--paper) !important; }
    .block-container { max-width: 1360px; padding: 2rem 2.5rem 7rem; }
    [data-testid="stSidebar"] { background: #edf2eb !important; border-right: 1px solid var(--line); }
    h1, h2, h3, h4, p, li, label, legend { color: var(--ink) !important; letter-spacing: 0; }
    h1 { font-family: Georgia, "Times New Roman", serif; font-size: 2.65rem; font-weight: 500; }
    [data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"],
    [data-testid="stExpander"] summary, [data-testid="stSidebar"] { color: var(--ink) !important; }
    [data-testid="stCaptionContainer"] p, [data-testid="stMetricLabel"] { color: var(--muted) !important; }
    [data-testid="stMetric"] { background: #fff; border: 1px solid var(--line); border-radius: 4px; padding: 1rem 1.15rem; }
    [data-testid="stMetricValue"] { color: var(--ink) !important; }
    [data-testid="stChatMessage"] { border-bottom: 1px solid var(--line); background: #fff; }
    [data-testid="stChatInput"] { border-color: #9aa9a1 !important; background: #fff !important; }
    [data-testid="stChatInput"] textarea, input, textarea { color: var(--ink) !important; background: #fff !important; }
    [data-testid="stChatInput"] textarea::placeholder, input::placeholder, textarea::placeholder { color: #53625c !important; opacity: 1; }
    .masthead { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--line); padding:0 0 1rem; margin-bottom:2.1rem; }
    .brand-mark { color:var(--green); font-size:.78rem; font-weight:700; letter-spacing:0; text-transform:uppercase; }
    .runtime-mark { color:var(--muted); font-size:.78rem; }
    .section-kicker { color:var(--green); font-size:.74rem; font-weight:700; text-transform:uppercase; margin:1.6rem 0 .45rem; }
    .note { color:var(--muted); font-size:.82rem; padding-top:.35rem; }
    div[data-testid="stButton"] button { border-radius:3px; border-color:#9aa9a1; background:#fff !important; color:var(--ink) !important; }
    div[data-testid="stButton"] button p { color:var(--ink) !important; }
    div[data-testid="stButton"] button:hover { border-color:var(--green); color:var(--green) !important; }
    div[data-testid="stButton"] button:hover p { color:var(--green) !important; }
    @media (max-width: 900px) {
        [data-testid="stHorizontalBlock"] { flex-wrap: wrap; gap: .8rem; }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex: 1 1 calc(50% - .8rem) !important;
            min-width: calc(50% - .8rem) !important;
            max-width: calc(50% - .8rem) !important;
        }
        .block-container { padding: 1.25rem 1rem 6rem; }
        h1 { font-size: 2rem; }
        .masthead { align-items: flex-start; flex-direction: column; gap: .3rem; }
    }
    @media (max-width: 520px) {
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex-basis: 100% !important;
            min-width: 100% !important;
            max-width: 100% !important;
        }
    }
    @media (max-width: 900px) {
        .st-key-charts [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex-basis: 100% !important;
            min-width: 100% !important;
            max-width: 100% !important;
        }
    }
    @media (max-width: 700px) { .block-container { padding:1.25rem 1rem 6rem; } h1 { font-size:2rem; } .masthead { margin-bottom:1.4rem; } }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Preparing the local commerce data...")
def get_database() -> Path:
    initialize_database(DATA_DIRECTORY, DATABASE_PATH)
    return DATABASE_PATH


@st.cache_data(show_spinner="Reading the Olist overview...")
def get_overview() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    database_path = get_database()
    summary = run_read_only_query(
        database_path,
        """SELECT
            (SELECT COUNT(*) FROM orders) AS order_count,
            (SELECT COUNT(DISTINCT customer_unique_id) FROM customers) AS customer_count,
            (SELECT ROUND(SUM(payment_value), 2) FROM payments) AS customer_payments,
            (SELECT SUBSTR(MIN(order_purchase_timestamp), 1, 7) FROM orders) AS first_month,
            (SELECT SUBSTR(MAX(order_purchase_timestamp), 1, 7) FROM orders) AS last_month""",
    ).rows[0]
    monthly_payments = run_read_only_query(
        database_path,
        """SELECT SUBSTR(o.order_purchase_timestamp, 1, 7) AS month,
                  ROUND(SUM(p.payment_value), 2) AS customer_payments
           FROM orders AS o JOIN payments AS p ON p.order_id = o.order_id
           GROUP BY month ORDER BY month""",
    ).rows
    top_categories = run_read_only_query(
        database_path,
        """SELECT COALESCE(t.product_category_name_english, p.product_category_name) AS category,
                  ROUND(SUM(i.price), 2) AS item_value
           FROM order_items AS i
           JOIN products AS p ON p.product_id = i.product_id
           LEFT JOIN category_translation AS t
             ON t.product_category_name = p.product_category_name
           WHERE p.product_category_name IS NOT NULL
           GROUP BY category ORDER BY item_value DESC LIMIT 6""",
    ).rows
    return summary, monthly_payments, top_categories


def render_chart(evidence: dict[str, Any]) -> None:
    rows = evidence.get("rows", [])
    if not rows:
        return

    frame = pd.DataFrame(rows)
    if len(frame.columns) < 2:
        return

    numeric_columns = [
        column
        for column in frame.columns[1:]
        if pd.to_numeric(frame[column], errors="coerce").notna().any()
    ]
    if not numeric_columns:
        return

    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    x_column = frame.columns[0]
    chart_title = "Monthly trend" if any(
        marker in x_column.lower() for marker in ("date", "month", "year")
    ) else "Comparison"
    chart_factory = px.line if chart_title == "Monthly trend" else px.bar
    figure = chart_factory(
        frame,
        x=x_column,
        y=numeric_columns,
        title=chart_title,
        markers=chart_title == "Monthly trend",
        color_discrete_sequence=["#16725b", "#e2a84a", "#7d9e3b", "#d77758"],
    )
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#17231f",
        margin=dict(l=12, r=12, t=48, b=12),
        legend_title_text="",
        xaxis_title=None,
        yaxis_title=None,
    )
    figure.update_xaxes(showgrid=False)
    figure.update_yaxes(gridcolor="#dce3dd", zeroline=False)
    st.plotly_chart(figure, width="stretch")


def render_evidence(evidence: dict[str, Any]) -> None:
    rows = evidence.get("rows", [])
    if rows:
        render_chart(evidence)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        if evidence.get("truncated"):
            st.caption("Showing the first 300 rows. Refine the question to narrow the result.")
    with st.expander("SQL and evidence"):
        st.code(evidence.get("sql", ""), language="sql")
        st.caption("The table and chart above are generated only from these returned rows.")


def answer_question(question: str) -> None:
    st.session_state.history.append({"role": "user", "content": question})
    try:
        database_path = get_database()
        result = ask_agent_sync(question, database_path)
        evidence = None
        if result.evidence:
            evidence = {
                "sql": result.evidence.sql,
                "rows": result.evidence.rows,
                "truncated": result.evidence.truncated,
            }
        st.session_state.history.append(
            {"role": "assistant", "content": result.answer, "evidence": evidence}
        )
    except AgentConfigurationError as error:
        st.session_state.history.append(
            {"role": "assistant", "content": str(error), "evidence": None}
        )
    except Exception as error:
        st.session_state.history.append(
            {
                "role": "assistant",
                "content": f"I couldn't complete that analysis ({type(error).__name__}). Check the local data and Ollama configuration, then try again.",
                "evidence": None,
            }
        )


if "history" not in st.session_state:
    st.session_state.history = []

with st.sidebar:
    st.markdown("### Data source")
    st.markdown("Olist Brazilian e-commerce\n\n2016 to 2018")
    st.markdown('<div class="status-line">Ollama · local model · read-only SQL</div>', unsafe_allow_html=True)
    with st.expander("Available fields"):
        st.code(describe_schema(), language="text")
    st.markdown("### Try a question")
    for index, (_, question_text) in enumerate(QUICK_QUESTIONS):
        if st.button(question_text, key=f"sample_{index}", width="stretch"):
            st.session_state.pending_question = question_text
    st.caption("Customer segments, profit, costs, and causal drivers are not present in this data.")

st.markdown(
    '<div class="masthead"><span class="brand-mark">Olist / Commerce intelligence</span>'
    '<span class="runtime-mark">Local model · No API fees</span></div>',
    unsafe_allow_html=True,
)

if st.session_state.history:
    st.title("Ask the data")
    for message in st.session_state.history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant" and message.get("evidence"):
                render_evidence(message["evidence"])
else:
    st.title("Olist, at a glance")
    st.caption("Brazilian e-commerce · September 2016 to October 2018")

    summary, monthly_payments, top_categories = get_overview()
    metric_columns = st.columns(4)
    metric_columns[0].metric("Orders", f"{summary['order_count']:,}")
    metric_columns[1].metric("Unique customers", f"{summary['customer_count']:,}")
    metric_columns[2].metric("Customer payments · R$", f"{summary['customer_payments']:,.0f}")
    metric_columns[3].metric("Coverage", f"{summary['first_month']} — {summary['last_month']}")

    st.markdown('<div class="section-kicker">Start with a question</div>', unsafe_allow_html=True)
    question_columns = st.columns(4)
    for index, (label, question_text) in enumerate(QUICK_QUESTIONS):
        if question_columns[index].button(label, key=f"quick_{index}", width="stretch"):
            st.session_state.pending_question = question_text

    with st.container(key="charts"):
        chart_columns = st.columns([1.5, 1])
        with chart_columns[0]:
            st.markdown('<div class="section-kicker">01 / Payments</div>', unsafe_allow_html=True)
            st.subheader("Customer payments by month")
            payment_frame = pd.DataFrame(monthly_payments)
            payment_chart = px.area(
                payment_frame,
                x="month",
                y="customer_payments",
                color_discrete_sequence=["#176f59"],
            )
            payment_chart.update_traces(fillcolor="rgba(23,111,89,.12)", line_width=2)
            payment_chart.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="#182622", margin=dict(l=8, r=8, t=10, b=8),
                xaxis_title=None, yaxis_title="R$", showlegend=False,
            )
            payment_chart.update_xaxes(showgrid=False)
            payment_chart.update_yaxes(gridcolor="#d9e1da", zeroline=False)
            st.plotly_chart(payment_chart, width="stretch")
        with chart_columns[1]:
            st.markdown('<div class="section-kicker">02 / Merchandise</div>', unsafe_allow_html=True)
            st.subheader("Highest-value categories")
            category_frame = pd.DataFrame(top_categories).sort_values("item_value")
            category_chart = px.bar(
                category_frame,
                x="item_value",
                y="category",
                orientation="h",
                color_discrete_sequence=["#d28a3d"],
            )
            category_chart.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="#182622", margin=dict(l=8, r=8, t=10, b=8),
                xaxis_title="R$", yaxis_title=None, showlegend=False,
            )
            category_chart.update_xaxes(gridcolor="#d9e1da", zeroline=False)
            category_chart.update_yaxes(showgrid=False)
            st.plotly_chart(category_chart, width="stretch")

    st.markdown(
        '<p class="note">Payment totals include freight where charged and are not audited net revenue. '
        'Merchandise values exclude freight; margin and customer-segment fields are not available.</p>',
        unsafe_allow_html=True,
    )

    try:
        ensure_local_model_ready()
    except AgentConfigurationError as error:
        st.warning(str(error))

question = st.chat_input("Ask about payments, orders, products, or customers...")
if not question:
    question = st.session_state.pop("pending_question", None)
if question:
    answer_question(question)
    st.rerun()