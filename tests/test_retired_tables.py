"""Startup drops the pioneer lock tables, after counting their rows.

The live drop ships the same way every TaxSort schema change does: the next
process to open the vault runs ``_ensure_domain_schema``. These tests pin
that the three retired tables are counted (never read row-by-row) and then
dropped, and that a second run is a no-op once they are gone.
"""

from __future__ import annotations

from db.neon import _RETIRED_TABLES, _drop_retired_tables, _ensure_domain_schema


class FakeVault:
    """Records SQL and serves canned COUNT / to_regclass answers."""

    def __init__(self, counts: dict[str, int | None] | None = None) -> None:
        # name → row count; None means the table is already gone (COUNT errors).
        self.counts = counts or {name: 0 for name in _RETIRED_TABLES}
        self.present = {name for name, n in self.counts.items() if n is not None}
        self.sql: list[tuple[str, list | None]] = []

    def _t(self, table: str) -> str:
        return f"op.{table}"

    async def _execute(self, query: str, params: list | None = None) -> dict:
        self.sql.append((query, params))
        if query.startswith("SELECT COUNT(*)"):
            name = query.rsplit(".", 1)[-1]
            if name not in self.present:
                raise RuntimeError(f"undefined_table:{name}")
            return {"rows": [{"n": self.counts[name]}]}
        if query.startswith("SELECT to_regclass"):
            qualified = (params or [None])[0]
            name = str(qualified).split(".")[-1]
            value = qualified if name in self.present else None
            return {"rows": [{"name": value}]}
        if query.startswith("DROP TABLE IF EXISTS"):
            name = query.rsplit(".", 1)[-1]
            self.present.discard(name)
            return {"rows": []}
        return {"rows": []}


async def test_retired_tables_are_counted_then_dropped():
    vault = FakeVault({"tax_locks": 2, "tax_unlock_challenges": 0, "tax_verifications": 7})

    dropped = await _drop_retired_tables(vault)

    assert dropped == {
        "tax_locks": 2,
        "tax_unlock_challenges": 0,
        "tax_verifications": 7,
    }
    # Counts first, then DROP, then a presence check — and nothing that would
    # return a row's contents (no SELECT * / passphrase_hash / code).
    count_sql = [q for q, _ in vault.sql if q.startswith("SELECT COUNT(*)")]
    drop_sql = [q for q, _ in vault.sql if q.startswith("DROP TABLE IF EXISTS")]
    check_sql = [q for q, _ in vault.sql if q.startswith("SELECT to_regclass")]
    assert len(count_sql) == len(drop_sql) == len(check_sql) == 3
    for name in _RETIRED_TABLES:
        assert any(name in q for q in count_sql)
        assert any(name in q for q in drop_sql)
    assert not any(
        "passphrase" in q.lower() or "SELECT *" in q or " code" in q.lower()
        for q, _ in vault.sql
    )
    assert vault.present == set()


async def test_a_second_run_is_a_noop_once_the_tables_are_gone():
    vault = FakeVault({name: None for name in _RETIRED_TABLES})

    dropped = await _drop_retired_tables(vault)

    assert dropped == {name: None for name in _RETIRED_TABLES}
    assert all(q.startswith(("DROP TABLE IF EXISTS", "SELECT")) for q, _ in vault.sql)


async def test_ensure_schema_drops_the_retired_tables_after_creating_the_live_ones():
    vault = FakeVault({"tax_locks": 1, "tax_unlock_challenges": 0, "tax_verifications": 3})

    await _ensure_domain_schema(vault)

    creates = [q for q, _ in vault.sql if q.startswith("CREATE TABLE")]
    drops = [q for q, _ in vault.sql if q.startswith("DROP TABLE IF EXISTS")]
    assert creates, "live tables are still created"
    assert all(name not in " ".join(creates) for name in _RETIRED_TABLES)
    assert len(drops) == 3
    create_at = next(i for i, (q, _) in enumerate(vault.sql) if q.startswith("CREATE TABLE"))
    drop_at = next(i for i, (q, _) in enumerate(vault.sql) if q.startswith("DROP TABLE IF EXISTS"))
    assert create_at < drop_at
    assert vault.present == set()


def test_the_three_retired_names_are_exactly_the_pioneer_lock_tables():
    assert _RETIRED_TABLES == (
        "tax_locks",
        "tax_unlock_challenges",
        "tax_verifications",
    )
