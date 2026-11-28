# Architecture Decision Records

NEXUS engineering decisions, documented so future maintainers understand the "why" behind each choice.

---

## ADR-001: SQLite for Local Storage

**Status:** Accepted · **Date:** 2026-11-28

**Context:** NEXUS originally used append-only JSON Lines. Limitations: O(n) reads, no transactions, prone to partial writes on crash, no query capability.

**Decision:** Use SQLite with WAL journaling as the primary local storage. Legacy `.jsonl` files are migrated exactly once on first use. Explicit `.jsonl` paths continue working for tests.

**Consequences:** Storage is queryable, pruning is a single `DELETE`, and SQLite is in the Python standard library — zero new dependencies.

---

## ADR-002: Ordinary Least Squares for Capacity Forecasting

**Status:** Accepted · **Date:** 2026-11-28

**Context:** NEXUS must predict when disk/memory crosses a threshold. Predictions must be explainable and honest.

**Decision:** OLS linear regression over `(days, value)` points with four credibility gates: minimum samples (5), positive slope, r² ≥ 0.5, and a 90-day horizon. A prediction that fails any gate is not reported. Point estimates include a 95% confidence interval from the slope standard error.

**Rejected alternatives:** ARIMA/Kalman (opaque), neural networks (overkill), fixed-rate extrapolation (ignores noise). OLS with gates is verifiable by hand and honest about uncertainty.

**Consequences:** Property-based tests verify invariants across hundreds of generated inputs. The r² gate prevents false alarms on noisy data.

---

## ADR-003: Loopback-Only Web Console by Default

**Status:** Accepted · **Date:** 2026-11-28

**Context:** A monitoring endpoint accessible from the network is a common attack surface.

**Decision:** The web console binds to `127.0.0.1` by default. `--host` exists for deliberate expert exposure. Every endpoint is GET-only; mutations return 405. Optional `--token` with constant-time comparison. Rate limiting prevents refresh storms.

**Consequences:** Zero-config local use is safe by default. Remote access requires three explicit decisions: `--host`, `--token`, and a firewall rule.

---

## ADR-004: Hash-Chain Integrity for Audit Logs

**Status:** Accepted · **Date:** 2026-11-28

**Context:** Audit logs are the trust anchor for the safety model. Silent modification breaks the contract.

**Decision:** Every entry carries the SHA-256 of its predecessor, forming a chain. `verify_chain` recomputes and detects tampering at any position.

**Consequences:** Property-based tests (50 randomized trials) verify that tampering at any index is always caught. The chain adds no runtime overhead.