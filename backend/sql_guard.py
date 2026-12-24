"""
DATA INSIGHT AI — SQL safety layer.

The Data Query Agent may be driven by an LLM, so **every** statement is checked
here before it touches the database:

  * only a single read-only statement (SELECT / WITH ... SELECT)
  * no DDL / DML keywords anywhere (comments and string literals are stripped first)
  * no stacked statements, no `;` inside the statement
  * only allow-listed tables may be referenced
  * an automatic LIMIT is appended when missing
"""
from __future__ import annotations

import re

ALLOWED_TABLES = {
    # analytical tables (read-only role)
    "sales",
    "products",
    "regions",
    "customers",
    "v_monthly_sales",
    "v_product_sales",
    "v_region_sales",
    # application tables
    "reports",
    "query_logs",
    # metadata view used by the schema-introspection step (SELECT only)
    "information_schema",
}

FORBIDDEN = [
    "insert", "update", "delete", "drop", "alter", "truncate", "create", "grant",
    "revoke", "copy", "vacuum", "attach", "detach", "pragma", "call", "do",
    "merge", "execute", "commit", "rollback", "begin", "set", "into", "pg_sleep",
]


class UnsafeSQLError(ValueError):
    """Raised when a generated statement is rejected by the guard."""


def strip_sql(sql: str) -> str:
    """Remove comments and string literals so keyword checks cannot be tricked."""
    out = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and sql[i : i + 2] == "--":
            while i < n and sql[i] != "\n":
                i += 1
        elif ch == "/" and sql[i : i + 2] == "/*":
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n:
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append(" '' ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def validate_sql(sql: str, row_limit: int = 5000) -> str:
    """Validate a generated statement and return it (with a LIMIT applied)."""
    if not isinstance(sql, str) or not sql.strip():
        raise UnsafeSQLError("Empty SQL statement.")

    sql = sql.strip().rstrip(";").strip()

    # Comments are never needed in a generated analytical statement and they are
    # the classic way to smuggle a second statement past a naive validator.
    if "--" in sql or "/*" in sql:
        raise UnsafeSQLError("SQL comments ('--' or '/*') are not allowed in generated queries.")

    cleaned = strip_sql(sql)

    if ";" in cleaned:
        raise UnsafeSQLError("Stacked statements are not allowed (multiple ';').")

    lowered = re.sub(r"\s+", " ", cleaned.lower()).strip()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise UnsafeSQLError("Only SELECT / WITH ... SELECT statements are allowed.")

    for word in FORBIDDEN:
        if re.search(rf"\b{word}\b", lowered):
            raise UnsafeSQLError(f"Forbidden keyword detected: {word.upper()}")

    referenced = set(re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)", lowered))
    unknown = {t for t in referenced if t not in ALLOWED_TABLES}
    if unknown:
        raise UnsafeSQLError(f"Unknown / non-allowed table(s): {', '.join(sorted(unknown))}")

    if not referenced:
        raise UnsafeSQLError("Statement does not reference any known table.")

    if not re.search(r"\blimit\b", lowered):
        sql = f"{sql}\nLIMIT {row_limit}"
    return sql


def is_safe(sql: str, row_limit: int = 5000) -> tuple[bool, str]:
    try:
        return True, validate_sql(sql, row_limit)
    except UnsafeSQLError as exc:  # pragma: no cover - convenience wrapper
        return False, str(exc)
