"""Domain DB access via the OperatorRuntime's NeonVault.

The SDK's ``NeonPersistence`` gets the vault, runs ``_ensure_domain_schema``
once before any query, and schema-qualifies bare table names. This module
supplies TaxSort's DDL and table names.
"""

from __future__ import annotations

import logging
from typing import Any

from tollbooth.neon_persistence import NeonPersistence

logger = logging.getLogger(__name__)

_DOMAIN_TABLES = {
    "sessions": "tax_sessions",
    "raw_transactions": "tax_raw_transactions",
    "classifications": "tax_classifications",
    "rules": "tax_rules",
    "categories": "tax_categories",
    "api_usage": "tax_api_usage",
    "presence": "tax_presence",
    "feedback": "tax_feedback",
    "accounts": "tax_accounts",
    "share_tokens": "tax_share_tokens",
}


async def _obtain_vault() -> Any:
    from server import runtime  # deferred: server imports the tools that import this

    return await runtime.vault()


async def _ensure_domain_schema(vault: Any) -> None:
    """Create domain tables in the operator's schema."""
    t = vault._t

    stmts = [
        (f"CREATE TABLE IF NOT EXISTS {t('tax_sessions')} ("
        "id TEXT PRIMARY KEY, "
        "owner_npub TEXT NOT NULL, "
        "label TEXT, "
        "created_at TIMESTAMPTZ DEFAULT NOW(), "
        "updated_at TIMESTAMPTZ DEFAULT NOW())"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_raw_transactions')} ("
        "id TEXT NOT NULL, "
        f"session_id TEXT NOT NULL REFERENCES {t('tax_sessions')}(id) ON DELETE CASCADE, "
        "PRIMARY KEY (id, session_id), "
        "date DATE NOT NULL, "
        "description TEXT NOT NULL, "
        "amount NUMERIC(12,2) NOT NULL, "
        "account TEXT NOT NULL, "
        "format TEXT NOT NULL, "
        "hint1 TEXT, hint2 TEXT, src_id TEXT, "
        "ambiguous BOOLEAN DEFAULT FALSE, "
        "imported_at TIMESTAMPTZ DEFAULT NOW())"),

        f"CREATE INDEX IF NOT EXISTS idx_raw_tx_session ON {t('tax_raw_transactions')}(session_id)",
        f"CREATE INDEX IF NOT EXISTS idx_raw_tx_date ON {t('tax_raw_transactions')}(session_id, date)",

        (f"CREATE TABLE IF NOT EXISTS {t('tax_classifications')} ("
        "raw_transaction_id TEXT NOT NULL, "
        "session_id TEXT NOT NULL, "
        f"FOREIGN KEY (raw_transaction_id, session_id) "
        f"REFERENCES {t('tax_raw_transactions')}(id, session_id) ON DELETE CASCADE, "
        "PRIMARY KEY (raw_transaction_id, session_id), "
        "category TEXT NOT NULL, "
        "subcategory TEXT NOT NULL, "
        "confidence TEXT, "
        "reason TEXT, "
        "merchant TEXT, "
        "description_override TEXT, "
        "classified_by TEXT NOT NULL DEFAULT 'ai', "
        "classified_at TIMESTAMPTZ DEFAULT NOW())"),

        f"CREATE INDEX IF NOT EXISTS idx_cls_session ON {t('tax_classifications')}(session_id)",
        f"CREATE INDEX IF NOT EXISTS idx_cls_category ON {t('tax_classifications')}(session_id, category)",

        (f"CREATE TABLE IF NOT EXISTS {t('tax_rules')} ("
        "id SERIAL PRIMARY KEY, "
        f"session_id TEXT REFERENCES {t('tax_sessions')}(id) ON DELETE CASCADE, "
        "owner_npub TEXT NOT NULL, "
        "description_pattern TEXT NOT NULL, "
        "amount_operator TEXT, "
        "amount_value NUMERIC(12,2), "
        "category TEXT NOT NULL, "
        "subcategory TEXT NOT NULL, "
        "new_description TEXT, "
        "created_at TIMESTAMPTZ DEFAULT NOW())"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_categories')} ("
        "id SERIAL PRIMARY KEY, "
        "owner_npub TEXT NOT NULL, "
        "category TEXT NOT NULL, "
        "subcategory TEXT NOT NULL, "
        "created_at TIMESTAMPTZ DEFAULT NOW(), "
        "UNIQUE (owner_npub, category, subcategory))"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_api_usage')} ("
        "id SERIAL PRIMARY KEY, "
        "session_id TEXT, "
        "npub TEXT NOT NULL, "
        "calls INTEGER NOT NULL DEFAULT 0, "
        "input_tokens INTEGER NOT NULL DEFAULT 0, "
        "output_tokens INTEGER NOT NULL DEFAULT 0, "
        "model TEXT NOT NULL DEFAULT '', "
        "created_at TIMESTAMPTZ DEFAULT NOW())"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_share_tokens')} ("
        "token TEXT PRIMARY KEY, "
        f"session_id TEXT NOT NULL REFERENCES {t('tax_sessions')}(id) ON DELETE CASCADE, "
        "created_by TEXT NOT NULL, "
        "expires_at TIMESTAMPTZ, "
        "created_at TIMESTAMPTZ DEFAULT NOW())"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_presence')} ("
        "session_id TEXT NOT NULL, "
        "npub TEXT NOT NULL, "
        "last_seen_at TIMESTAMPTZ DEFAULT NOW(), "
        "PRIMARY KEY (session_id, npub))"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_accounts')} ("
        f"session_id TEXT NOT NULL REFERENCES {t('tax_sessions')}(id) ON DELETE CASCADE, "
        "account_name TEXT NOT NULL, "
        "account_type TEXT NOT NULL DEFAULT 'unknown', "
        "PRIMARY KEY (session_id, account_name))"),

        (f"CREATE TABLE IF NOT EXISTS {t('tax_feedback')} ("
        "id SERIAL PRIMARY KEY, "
        "npub TEXT NOT NULL, "
        "github_issue_number INTEGER, "
        "title TEXT NOT NULL, "
        "body TEXT, "
        "category TEXT DEFAULT 'feedback', "
        "contact TEXT, "
        "created_at TIMESTAMPTZ DEFAULT NOW())"),
    ]
    for stmt in stmts:
        try:
            await vault._execute(stmt)
        except Exception as e:  # noqa: BLE001
            logger.error("Schema DDL failed: %s\nSQL: %s", e, stmt[:200])

    # Pioneer lock/unlock/verification tables, retired in #260. Count (no
    # row contents), then drop. Idempotent: once they are gone the COUNT
    # misses and the DROP is a no-op. Same pattern ChartRemotely uses in
    # ensure_schema for tables it has replaced.
    await _drop_retired_tables(vault)


_RETIRED_TABLES = ("tax_locks", "tax_unlock_challenges", "tax_verifications")


async def _drop_retired_tables(vault: Any) -> dict[str, int | None]:
    """Count, then DROP, the pioneer lock tables. Returns name → row count.

    A missing table is recorded as ``None``. Counts only — never row contents.
    """
    t = vault._t
    dropped: dict[str, int | None] = {}
    for gone in _RETIRED_TABLES:
        qualified = t(gone)
        n: int | None = None
        try:
            result = await vault._execute(f"SELECT COUNT(*) AS n FROM {qualified}")
            rows = result.get("rows", []) if isinstance(result, dict) else []
            if rows:
                n = int(rows[0]["n"])
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "Retired table %s already gone or unreadable (%s)",
                gone, type(exc).__name__,
            )
        else:
            logger.info("Dropping retired table %s (%s rows)", gone, n)
        try:
            await vault._execute(f"DROP TABLE IF EXISTS {qualified}")
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to drop retired table %s: %s", gone, exc)
            continue
        dropped[gone] = n
        try:
            check = await vault._execute(
                "SELECT to_regclass($1) AS name", [qualified],
            )
            rows = check.get("rows", []) if isinstance(check, dict) else []
            still = rows[0].get("name") if rows else None
            if still:
                logger.error("Retired table %s still present after DROP", gone)
            else:
                logger.info("Retired table %s is gone", gone)
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "Could not confirm drop of %s (%s)", gone, type(exc).__name__,
            )
    return dropped


_db = NeonPersistence(
    _obtain_vault,
    ensure_domain_schema=_ensure_domain_schema,
    domain_tables=_DOMAIN_TABLES,
)

execute = _db.execute
fetch = _db.fetch
fetchrow = _db.fetchrow
executemany = _db.executemany
