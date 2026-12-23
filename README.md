# taxsort-mcp

[MCP](https://modelcontextprotocol.io/) server for personal tax transaction classification (US Schedule A & C). Built on [FastMCP](https://github.com/jlowin/fastmcp), monetized via [Tollbooth DPYC](https://github.com/lonniev/tollbooth-dpyc)&trade; Lightning micropayments.

> Don't Pester Your Customer&trade; (DPYC&trade;) &mdash; API monetization for Entrepreneurial Bitcoin Advocates

*Inspired by [The Phantom Tollbooth](https://en.wikipedia.org/wiki/The_Phantom_Tollbooth) by Norton Juster, illustrated by Jules Feiffer (1961).*

## What It Does

Import bank CSV exports (SoFi, Chase, Schwab, US Bank, PayPal, Coinbase), classify transactions into IRS tax categories using a model router (OpenRouter by default), review and override classifications, generate tax summaries grouped by IRS line item, and track API usage costs.

## Tools

Domain tools take the patron's `npub` and nothing else for identity: the connection proves it, either by signing each request with the npub's key (NIP-98) or as an OAuth holder connection that earned a grant through `request_npub_proof` / `receive_npub_proof`. The patron names the grant's lifetime in their DM reply ("Remember for": 2 hours when they name none, 90 days at most). That lifetime is the session timeout: once it runs out every call answers `proof_required` / `proof_invalid` and the patron signs in again the same way. The web app's Log out drops the grant from its connection sooner. There is no separate lock or unlock step.

### Sessions

| Tool | Description |
|------|-------------|
| `create_session` | Create a tax session for a year |
| `list_sessions` | List your sessions |
| `get_session` | Session details + stats |
| `session_heartbeat` | Presence heartbeat; returns who else is active in the session |

### Sign in (standard tools from the wheel)

| Tool | Description |
|------|-------------|
| `request_npub_proof` | Sign in: send the Secure Courier DM; returns a `nonce` |
| `receive_npub_proof` | Collect the signed reply with that `nonce`; the connection then holds the npub until the duration the patron named |
| `check_proof_status` | Whether, and until when, this connection holds the npub |

### Import

| Tool | Description |
|------|-------------|
| `import_csv` | Import CSV &mdash; idempotent, preserves user edits |
| `get_import_stats` | Import sources, date ranges, ambiguous counts |

### Transactions

| Tool | Description |
|------|-------------|
| `get_transactions` | Filter by category, month, account, date range, search, unclassified-only |
| `get_transactions_paged` | Server-side filtered, grouped, sorted, paginated transactions |
| `save_classifications` | Bulk write classifications from the FE (JSON array) |
| `delete_classification` | Remove a single classification, reverting to unclassified |
| `clear_transactions` | Delete all transactions and classifications for a session |
| `delete_account_transactions` | Delete all transactions for a specific imported account |
| `reset_classifications` | Delete all classifications but keep the imported transactions |
| `get_amount_neighbors` | Fetch transactions with the same amount within &plusmn;N days (duplicate detection) |

### Accounts

| Tool | Description |
|------|-------------|
| `get_accounts` | List all accounts in a session with types and transaction counts |
| `set_account_type` | Set an account's type: bank, card, investment, or loan |

### Summaries

| Tool | Description |
|------|-------------|
| `get_summary` | Grouped spending totals by IRS line, category, month, account |

### Rules

| Tool | Description |
|------|-------------|
| `get_rules` | Get patron's classification rules |
| `save_rule` | Create a description-pattern + optional amount-filter &rarr; subcategory rule |
| `delete_rule` | Delete a rule by ID |
| `apply_rules` | Re-apply all rules to unclassified transactions |
| `count_rule_matches` | Live preview of how many transactions match a rule pattern |

### Custom Categories

| Tool | Description |
|------|-------------|
| `get_custom_categories` | Get custom categories defined by this user |
| `save_custom_category` | Add a custom category/subcategory |
| `delete_custom_category` | Delete a custom category |

### Sharing

| Tool | Description |
|------|-------------|
| `create_share_token` | Generate a token to share session with spouse |
| `load_share_token` | Load a shared session via token |

### AI Advisors

| Tool | Description |
|------|-------------|
| `ask_advisor` | Ask the Financial Advisor about using TaxSort |
| `ask_tax_researcher` | Ask the Tax Code Researcher about IRS provisions |

### API Usage & Feedback

| Tool | Description |
|------|-------------|
| `report_api_usage` | Report model-router API usage from FE classification for cost tracking |
| `get_api_usage_stats` | Get aggregated API usage statistics for cost analysis |
| `get_llm_key` | Get the model-router API key, base URL, and model for FE-driven classification |
| `get_github_token` | Get the GitHub token for creating feedback issues |
| `create_feedback_issue` | Create a GitHub issue for bug reports, feature requests, or feedback |
| `list_feedback_issues` | List feedback issues submitted by this patron |

### Standard DPYC&trade; (from tollbooth-dpyc wheel)

`register_standard_tools()` mounts the wheel's full set, including `session_status`, `check_balance`, `account_statement`, `purchase_credits`, `check_payment`, `check_price`, `service_status`, `request_credential_channel`, `receive_credentials`, `forget_credentials`, `request_npub_proof`, `receive_npub_proof`, `check_proof_status`, `held_identities`, the pricing-model and coupon tools, `request_adoption`, `report_issue`, and the delegated `oracle_*` tools. See the [tollbooth-dpyc README](https://github.com/lonniev/tollbooth-dpyc) for the list.

## Server-Side Pagination

`get_transactions_paged` performs filtering, grouping, sorting, and pagination entirely on the server. This is more efficient than fetching all transactions and processing client-side.

- `group_by`: `none`, `category`, `subcategory`, `account`, `month`
- `group_sort`: `asc` or `desc` (controls group ordering)
- `sort_col` + `sort_dir`: row ordering within each group
- `page` + `page_size`: zero-indexed pagination

## Amount Filter Expressions

Rules (`save_rule`, `count_rule_matches`) support compound filters with `amount_operator` and `amount_value`:

| Operator | Meaning |
|----------|---------|
| `lt` | Less than (`<-95` matches debits over $95) |
| `lte` | Less than or equal |
| `gt` | Greater than (`gte 50` matches amounts $50+) |
| `gte` | Greater than or equal |
| `eq` | Exact match (`!33` style negation not supported &mdash; use `neq`) |
| `neq` | Not equal |

Examples: `<-95` (debits exceeding $95), `[0..10)` (range via two rules), `gte 50`.

## Dual Classification

- **`save_classifications`** &mdash; bulk write from the frontend. Accepts a JSON array of `{id, category, subcategory, ...}` objects. Used during AI classification and manual review.
- **`delete_classification`** &mdash; single revert. Removes one classification, returning the transaction to unclassified state.

## Architecture

- **Pure MCP** &mdash; no custom REST endpoints. Horizon exposes Streamable HTTP (JSON-RPC 2.0)
- **Web app** &mdash; `frontend/` (React + Vite on Cloudflare Pages, https://taxsort-app.pages.dev) calls the same MCP tools
- **One env var** &mdash; `TOLLBOOTH_NOSTR_OPERATOR_NSEC`. Neon database provisioned automatically by Authority. BTCPay, the model-router API key (`llm_api_key`, OpenRouter by default) and an optional GitHub token (for feedback issues) delivered via Secure Courier. Optional `TOLLBOOTH_LLM_ENDPOINT`, `TOLLBOOTH_LLM_MODEL_WRITER` and `TOLLBOOTH_LLM_MODEL_READER` override the fleet defaults from `tollbooth.llm_route`.
- **Per-npub isolation** &mdash; each patron's transactions, rules, and sessions are keyed by their Nostr public key
- **NeonVault** &mdash; all persistence via Neon's HTTP SQL API (httpx, no asyncpg)
- **Data at rest** &mdash; tax sessions, transactions, classifications and rules are ordinary rows in the operator's Neon schema. TaxSort adds no encryption of its own, so the operator can read them; the wheel encrypts the credit ledger and vaulted credentials with a key derived from the operator's nsec
- **Tollbooth DPYC&trade;** &mdash; pre-funded Lightning balances, Authority-certified purchases, constraint-driven pricing

## Getting Started

```bash
pip install -e ".[dev]"
export TOLLBOOTH_NOSTR_OPERATOR_NSEC=nsec1...
python server.py
```

The domain schema is created automatically the first time the vault is used.

### Operator Onboarding

1. Generate a Nostr keypair, set `TOLLBOOTH_NOSTR_OPERATOR_NSEC`
2. Deploy to [Horizon](https://app.fastmcp.ai)
3. Get adopted by an Authority: call `request_adoption(authority_npub=..., service_url=...)` on your own MCP, signed with your operator nsec; the Authority's owner approves it
4. Deliver credentials via Secure Courier (`request_credential_channel(sender_npub=<operator npub>, service=...)` returns a `nonce`; reply to the DM, then `receive_credentials(sender_npub=..., service=..., nonce=...)`):
   ```json
   {
     "btcpay_host": "https://btcpay.example.com",
     "btcpay_api_key": "...",
     "btcpay_store_id": "...",
     "llm_api_key": "sk-or-...",
     "github_token": "(optional) token that can open issues for feedback"
   }
   ```

---

## DPYC&trade; Social Contract

Part of the [DPYC&trade; Social Contract](https://github.com/lonniev/dpyc-community) &mdash; a network of monetized MCP services where AI agents pay for what they use via Bitcoin Lightning.

<!-- dpyc-family -->
## Part of Tollbooth DPYC™

This service is one of the Tollbooth DPYC™ family of MCP servers.
Browse them all in the [MCP catalog](https://cafe.tollbooth-dpyc.com/collections/mcps).
The [DPYC Oracle](https://dpyc-oracle.fastmcp.app/mcp) lists the live network with its free `list_services` tool.

## License

Apache License 2.0. Copyright 2026 Lonnie VanZandt.
