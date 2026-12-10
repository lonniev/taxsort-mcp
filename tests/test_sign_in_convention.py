"""Sign-in and its timeout follow the fleet convention, not TaxSort's old lock.

TaxSort used to run its own inactivity lock: a ``tax_locks`` table no tool
ever consulted, an unlock that accepted the fixed words "Approve Unlock", and
a passphrase hash it described as an encryption key. None of it gated a
single call. The convention every newer DPYC MCP follows is the wheel's:

- Sign in = ``request_npub_proof`` / ``receive_npub_proof``. The patron's signed
  reply names how long to be remembered, and the operator signs a grant that
  expires then.
- Every call that names an npub passes the wheel's proof gate
  (``OperatorRuntime.prove_caller`` via ``paid_tool``). A lapsed grant is the
  session timeout; a revoked one is a sign-out.

These tests drive real TaxSort tools through that gate with real
operator-signed grants. Only the holder's wallet lookup is stubbed (it lives
in Neon), and the domain body is replaced with a recorder so the test can say
whether the gate let the call through.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from pynostr.key import PrivateKey  # type: ignore[import-untyped]
from tollbooth.constants import ErrorCode
from tollbooth.identity_credential import sign_proof_grant
from tollbooth.proven_npub import DEFAULT_PROVEN_TTL, MAX_PROVEN_TTL, ProofGrantRevocations

import server

RETIRED_TOOLS = ("verify_passphrase", "request_unlock", "check_unlock")
# tollbooth-dpyc 0.139.0 removed OpenTimestamps ledger notarization.
RETIRED_NOTARIZATION_TOOLS = (
    "notarize_ledger",
    "get_notarization_proof",
    "list_notarizations",
)
SIGN_IN_TOOLS = ("request_npub_proof", "receive_npub_proof", "check_proof_status")


def _grant_envelope(operator_nsec: str, patron_npub: str, ttl_seconds: int) -> str:
    """What ``receive_npub_proof`` puts in a holder's wallet: ``{"grant": <kind-30080>}``."""
    grant = sign_proof_grant(
        patron_npub=patron_npub,
        operator_nsec=operator_nsec,
        challenge_hash=hashlib.sha256(b"bold-hawk-42").hexdigest(),
        patron_sig="ab" * 64,
        patron_event_id="seal-1",
        ttl_seconds=ttl_seconds,
    )
    return json.dumps({"grant": json.loads(grant)}, separators=(",", ":"))


class _Recorder:
    """Stands in for a domain body; remembers whether the gate let a call reach it."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return {"sessions": [], "reached": True}


@pytest.fixture()
def gate(monkeypatch):
    """The real proof gate, with this test's operator key and wallet contents.

    Returns a function ``hold(envelope)`` that sets what the calling holder's
    wallet holds for the npub, plus the operator nsec, the revocation store
    and the domain-body recorder.
    """
    op = PrivateKey()
    held = {"envelope": ""}

    async def _held_envelope(npub: str) -> str:
        return held["envelope"]

    revocations = ProofGrantRevocations(vault=None)

    async def _revocations():
        return revocations

    async def _passthrough_warning(result, npub):
        return result

    class _Ledger:
        """The no-charge path only counts usage; the real cache lives in Neon."""

        def __init__(self) -> None:
            self.usage: list[tuple[str, str]] = []

        def note_usage(self, npub: str, name: str) -> None:
            self.usage.append((npub, name))

    ledger = _Ledger()

    async def _ledger_cache():
        return ledger

    rt = server.runtime
    monkeypatch.setattr(rt, "_holder_auth_url", "https://taxsort-mcp.fastmcp.app")
    monkeypatch.setattr(rt, "_held_envelope", _held_envelope)
    monkeypatch.setattr(rt, "operator_pubkey_hex", lambda: op.public_key.hex())
    monkeypatch.setattr(rt, "proof_grant_revocations", _revocations)
    # Post-call bookkeeping talks to Neon and the Authority; not under test here.
    # 0.139.0 removed the ledger-notarization hook, so there is nothing to stub.
    monkeypatch.setattr(rt, "fire_and_forget_demand_increment", lambda *a, **k: None)
    monkeypatch.setattr(rt, "fire_and_forget_supply_increment", lambda *a, **k: None)
    monkeypatch.setattr(rt, "inject_low_balance_warning", _passthrough_warning)
    monkeypatch.setattr(rt, "ledger_cache", _ledger_cache)

    body = _Recorder()
    import tools.sessions
    monkeypatch.setattr(tools.sessions, "list_sessions", body)

    def hold(envelope: str) -> None:
        held["envelope"] = envelope

    return {
        "hold": hold, "operator_nsec": op.bech32(), "revocations": revocations,
        "body": body, "ledger": ledger,
    }


@pytest.fixture()
def patron() -> str:
    return PrivateKey().public_key.bech32()


# ---------------------------------------------------------------------------
# The gate: signed in, timed out, signed out
# ---------------------------------------------------------------------------


async def test_a_live_sign_in_reaches_the_tool(gate, patron):
    gate["hold"](_grant_envelope(gate["operator_nsec"], patron, DEFAULT_PROVEN_TTL))

    result = await server.list_sessions(npub=patron)

    assert result == {"sessions": [], "reached": True}
    assert gate["body"].calls == [{"owner_npub": patron}]
    assert gate["ledger"].usage == [(patron, "taxsort_list_sessions")]


async def test_a_lapsed_sign_in_is_the_session_timeout(gate, patron):
    # The duration the patron named has run out: the grant expired 5 s ago.
    gate["hold"](_grant_envelope(gate["operator_nsec"], patron, -5))

    result = await server.list_sessions(npub=patron)

    assert result["success"] is False
    assert result["error_code"] == ErrorCode.PROOF_INVALID
    assert result["reason"] == "expired"
    assert gate["body"].calls == []


async def test_never_signed_in_is_told_how_to_sign_in(gate, patron):
    gate["hold"]("")

    result = await server.list_sessions(npub=patron)

    assert result["error_code"] == ErrorCode.PROOF_REQUIRED
    assert any("request_npub_proof" in step for step in result["next_steps"])
    assert gate["body"].calls == []


async def test_a_revoked_sign_in_no_longer_works(gate, patron):
    # forget_credentials writes this watermark: every grant minted up to now is refused.
    gate["hold"](_grant_envelope(gate["operator_nsec"], patron, DEFAULT_PROVEN_TTL))
    await gate["revocations"].revoke_all(patron)

    result = await server.list_sessions(npub=patron)

    assert result["error_code"] == ErrorCode.PROOF_INVALID
    assert result["reason"] == "revoked"
    assert gate["body"].calls == []


async def test_a_grant_for_one_npub_cannot_act_as_another(gate, patron):
    someone_else = PrivateKey().public_key.bech32()
    gate["hold"](_grant_envelope(gate["operator_nsec"], someone_else, DEFAULT_PROVEN_TTL))

    result = await server.list_sessions(npub=patron)

    assert result["error_code"] == ErrorCode.PROOF_INVALID
    assert gate["body"].calls == []


async def test_a_grant_signed_by_another_operator_is_refused(gate, patron):
    stranger = PrivateKey().bech32()
    gate["hold"](_grant_envelope(stranger, patron, DEFAULT_PROVEN_TTL))

    result = await server.list_sessions(npub=patron)

    assert result["error_code"] == ErrorCode.PROOF_INVALID
    assert gate["body"].calls == []


# ---------------------------------------------------------------------------
# What the patron picks: how long the sign-in lasts
# ---------------------------------------------------------------------------


def test_the_proof_dm_asks_how_long_to_remember_the_sign_in():
    from tollbooth.proven_npub import grant_ttl_seconds

    # The wheel's npub_ownership template offers "Remember for" (cache_duration);
    # TaxSort no longer overrides the reply field with a "passphrase".
    assert server.runtime._npub_proof_field == "confirm"
    assert server.runtime._on_npub_proven is None
    assert grant_ttl_seconds("") == DEFAULT_PROVEN_TTL == 2 * 3600
    assert grant_ttl_seconds("1d") == 86400
    assert grant_ttl_seconds("unlimited") == MAX_PROVEN_TTL


# ---------------------------------------------------------------------------
# Every domain tool sits behind the gate; the pioneer lock is gone
# ---------------------------------------------------------------------------


def test_every_domain_tool_passes_the_proof_gate():
    for identity in server.TOOL_REGISTRY.values():
        fn = getattr(server, identity.capability, None)
        assert fn is not None, f"{identity.capability} is registered but not defined"
        assert getattr(fn, "_tool_id", None) == identity.tool_id, (
            f"{identity.capability} is not wrapped by runtime.paid_tool"
        )


async def test_the_sign_in_tools_are_served_and_the_unlock_tools_are_not():
    names = {t.name for t in await server.mcp.list_tools()}

    for capability in SIGN_IN_TOOLS:
        assert f"taxsort_{capability}" in names
    for capability in RETIRED_TOOLS:
        assert f"taxsort_{capability}" not in names
        assert capability not in {ti.capability for ti in server.TOOL_REGISTRY.values()}
    for capability in RETIRED_NOTARIZATION_TOOLS:
        assert f"taxsort_{capability}" not in names


def test_the_runtime_has_no_ledger_notarizer():
    import inspect

    params = inspect.signature(type(server.runtime).__init__).parameters
    assert "ots_enabled" not in params
    assert "ots_calendars" not in params
    assert not hasattr(server.runtime, "fire_and_forget_notarize_if_stale")
    assert not hasattr(server.runtime, "notarization_status")


def test_no_domain_table_is_left_for_the_old_lock():
    from db.neon import _DOMAIN_TABLES

    for table in ("tax_locks", "tax_unlock_challenges", "tax_verifications"):
        assert table not in _DOMAIN_TABLES.values()
