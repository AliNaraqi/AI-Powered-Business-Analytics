from __future__ import annotations

import csv
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DATA_FILES = {
    "customers": "olist_customers_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}
ALLOWED_TABLES = frozenset(DATA_FILES)
SAFE_FUNCTIONS = frozenset(
    {
        "abs",
        "avg",
        "coalesce",
        "count",
        "date",
        "ifnull",
        "length",
        "lower",
        "max",
        "min",
        "nullif",
        "round",
        "strftime",
        "substr",
        "sum",
        "trim",
        "upper",
    }
)
MAX_SQL_LENGTH = 5_000
MAX_RESULT_ROWS = 300
QUERY_TIMEOUT_SECONDS = 3


@dataclass(frozen=True)
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool

    def as_json(self) -> str:
        return json.dumps(
            {
                "sql": self.sql,
                "columns": self.columns,
                "rows": self.rows,
                "truncated": self.truncated,
            },
            ensure_ascii=True,
        )


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def initialize_database(data_directory: Path, database_path: Path) -> None:
    """Import the supported CSVs into a local SQLite database once per app run."""
    data_directory = data_directory.resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(database_path) as connection:
        for table_name, file_name in DATA_FILES.items():
            csv_path = data_directory / file_name
            if not csv_path.is_file():
                raise FileNotFoundError(f"Required dataset not found: {csv_path}")

            with csv_path.open("r", encoding="utf-8-sig", newline="") as source:
                reader = csv.reader(source)
                headers = next(reader, None)
                if not headers:
                    raise ValueError(f"Dataset has no header row: {csv_path}")

                table = _quote_identifier(table_name)
                columns = ", ".join(
                    f"{_quote_identifier(header)} TEXT" for header in headers
                )
                connection.execute(f"DROP TABLE IF EXISTS {table}")
                connection.execute(f"CREATE TABLE {table} ({columns})")
                placeholders = ", ".join("?" for _ in headers)
                insert = f"INSERT INTO {table} VALUES ({placeholders})"
                connection.executemany(insert, reader)


def describe_schema() -> str:
    return """Available SQLite tables and columns:
- orders(order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at, order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date)
- payments(order_id, payment_sequential, payment_type, payment_installments, payment_value)
- customers(customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, customer_state)
- order_items(order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value)
- products(product_id, product_category_name, product_name_lenght, product_description_lenght, product_photos_qty, product_weight_g, product_length_cm, product_height_cm, product_width_cm)
- reviews(review_id, order_id, review_score, review_comment_title, review_comment_message, review_creation_date, review_answer_timestamp)
- sellers(seller_id, seller_zip_code_prefix, seller_city, seller_state)
- category_translation(product_category_name, product_category_name_english)

Metric guidance: SUM(payments.payment_value) is total customer payment (includes freight where charged), not audited net revenue. Item merchandise value is SUM(order_items.price). Join orders to payments by order_id and orders to customers by customer_id. No segment or margin field exists. The dataset does not establish causal explanations."""


def _authorize(
    action: int,
    arg1: str | None,
    arg2: str | None,
    *_: object,
) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and arg1 in ALLOWED_TABLES:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        function_name = (arg2 or arg1 or "").lower()
        if function_name in SAFE_FUNCTIONS:
            return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def run_read_only_query(database_path: Path, sql: str) -> QueryResult:
    cleaned_sql = re.sub(r"/\*.*?\*/|--[^\r\n]*", " ", sql, flags=re.DOTALL).strip()
    if not cleaned_sql or len(cleaned_sql) > MAX_SQL_LENGTH:
        raise ValueError("Query is empty or exceeds the 5,000 character limit.")
    if not re.match(r"(?is)^(select|with)\b", cleaned_sql):
        raise ValueError("Only SELECT queries are supported.")

    database_uri = f"file:{database_path.resolve().as_posix()}?mode=ro"
    deadline = time.monotonic() + QUERY_TIMEOUT_SECONDS
    with sqlite3.connect(database_uri, uri=True) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(_authorize)
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1_000)
        cursor = connection.execute(cleaned_sql)
        columns = [description[0] for description in cursor.description or []]
        fetched_rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)

    truncated = len(fetched_rows) > MAX_RESULT_ROWS
    rows = [
        dict(zip(columns, row, strict=True))
        for row in fetched_rows[:MAX_RESULT_ROWS]
    ]
    return QueryResult(sql=cleaned_sql, columns=columns, rows=rows, truncated=truncated)