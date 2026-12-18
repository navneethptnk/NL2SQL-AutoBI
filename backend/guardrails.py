"""Strict read-only SQL guardrails combining regex checks and sqlparse AST/token inspection."""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlparse
from sqlparse import tokens as T

FORBIDDEN_KEYWORDS: frozenset[str] = frozenset(
    {
        "DROP",
        "DELETE",
        "UPDATE",
        "INSERT",
        "ALTER",
        "TRUNCATE",
        "CREATE",
        "ATTACH",
        "DETACH",
        "PRAGMA",
        "VACUUM",
        "REINDEX",
        "GRANT",
        "REVOKE",
        "EXEC",
        "EXECUTE",
        "MERGE",
        "CALL",
        "COPY",
        "UPSERT",
        "RENAME",
        "LOCK",
        "SAVEPOINT",
        "COMMIT",
        "ROLLBACK",
        "BEGIN",
    }
)

FORBIDDEN_REGEX = re.compile(
    r"\b(" + "|".join(sorted(FORBIDDEN_KEYWORDS)) + r")\b",
    flags=re.IGNORECASE,
)

REPLACE_INTO_REGEX = re.compile(r"\bREPLACE\s+INTO\b", flags=re.IGNORECASE)
COMMENT_ON_REGEX = re.compile(r"\bCOMMENT\s+ON\b", flags=re.IGNORECASE)
INTO_OUTFILE_REGEX = re.compile(r"\bINTO\s+(OUTFILE|DUMPFILE)\b", flags=re.IGNORECASE)
SELECT_INTO_REGEX = re.compile(
    r"\bSELECT\b[\s\S]*?\bINTO\b\s+(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?[A-Za-z_\"`]",
    flags=re.IGNORECASE,
)
DANGEROUS_FUNCTIONS_REGEX = re.compile(
    r"\b(load_extension|fts3_tokenizer|writefile|readfile|edit|pg_sleep|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink)\s*\(",
    flags=re.IGNORECASE,
)
STRING_LITERAL_REGEX = re.compile(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    cleaned_sql: str
    error: str | None = None


def _strip_comments_and_whitespace(sql: str) -> str:
    return sqlparse.format(sql, strip_comments=True).strip()


def _mask_single_quoted_strings(sql: str) -> str:
    """Replace single-quoted string literals so regex checks do not flag literal values."""
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


def validate_sql(raw_sql: str) -> ValidationResult:
    """Validate that SQL is a single, strictly read-only SELECT or WITH statement.

    Defense-in-depth layers:
    1. Reject empty input and strip trailing semicolon.
    2. Parse via sqlparse and reject multi-statement payloads (stacked queries).
    3. Verify leading non-whitespace/non-comment token is SELECT or WITH.
    4. Walk all sqlparse tokens to reject any forbidden DML/DDL/admin keyword tokens.
    5. Run word-boundary regex on comment-stripped, string-masked SQL as a second barrier.
    """
    if not raw_sql or not raw_sql.strip():
        return ValidationResult(valid=False, cleaned_sql="", error="SQL query is empty.")

    stripped = _strip_comments_and_whitespace(raw_sql)
    if not stripped:
        return ValidationResult(
            valid=False,
            cleaned_sql="",
            error="SQL query contains only comments or whitespace.",
        )

    # Allow a single trailing semicolon, but reject stacked statements.
    if stripped.endswith(";"):
        stripped = stripped[:-1].strip()

    parsed = [stmt for stmt in sqlparse.parse(stripped) if stmt.value.strip()]
    if len(parsed) != 1:
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error="Multiple SQL statements are not allowed; only a single SELECT or WITH query is permitted.",
        )

    stmt = parsed[0]
    meaningful_tokens = [
        tok
        for tok in stmt.flatten()
        if not tok.is_whitespace and tok.ttype not in (T.Comment.Single, T.Comment.Multiline)
    ]
    if not meaningful_tokens:
        return ValidationResult(valid=False, cleaned_sql=stripped, error="No executable SQL tokens found.")

    first_token = meaningful_tokens[0]
    first_upper = first_token.value.upper()
    if first_upper not in ("SELECT", "WITH"):
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error=f"Only SELECT or WITH queries are permitted; found '{first_token.value}'.",
        )

    # Layer 1: AST / token-level keyword inspection (ignores string literals & column identifiers).
    for tok in meaningful_tokens:
        if tok.ttype in (T.String.Single, T.String.Symbol):
            continue
        upper_val = tok.value.upper()
        if tok.ttype in T.Keyword and upper_val in FORBIDDEN_KEYWORDS:
            return ValidationResult(
                valid=False,
                cleaned_sql=stripped,
                error=f"Forbidden SQL keyword detected: '{tok.value}'. Read-only queries only.",
            )
        # Catch SQLite PRAGMA or dialect keywords tokenized as Name/Generic
        if upper_val in ("PRAGMA", "ATTACH", "DETACH", "VACUUM") and tok.ttype not in (
            T.String.Single,
            T.String.Symbol,
        ):
            return ValidationResult(
                valid=False,
                cleaned_sql=stripped,
                error=f"Forbidden administrative command detected: '{tok.value}'.",
            )

    # Layer 2: Regex check on comment-stripped & string-masked SQL.
    masked = _mask_single_quoted_strings(stripped)
    if ";" in masked:
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error="Semicolons inside or separating statements are not allowed.",
        )

    if INTO_OUTFILE_REGEX.search(masked) or SELECT_INTO_REGEX.search(masked):
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error="SELECT INTO / INTO OUTFILE / DUMPFILE clauses are prohibited.",
        )

    if DANGEROUS_FUNCTIONS_REGEX.search(masked):
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error="Dangerous or side-effect SQL function detected; read-only analytical functions only.",
        )

    if REPLACE_INTO_REGEX.search(masked) or COMMENT_ON_REGEX.search(masked):
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error="REPLACE INTO / COMMENT ON statements are prohibited.",
        )

    match = FORBIDDEN_REGEX.search(masked)
    if match:
        return ValidationResult(
            valid=False,
            cleaned_sql=stripped,
            error=f"Forbidden SQL keyword detected by regex guardrail: '{match.group(1)}'.",
        )

    return ValidationResult(valid=True, cleaned_sql=stripped)
