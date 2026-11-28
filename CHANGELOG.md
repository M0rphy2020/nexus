# Changelog

All notable changes to NEXUS are documented here.

## [Unreleased] - 2026-11-28

### Added — production operations platform

- Added **webhook alerting** (`nexus/server/alerting.py`): when the scheduler's `observe` action produces a credible capacity forecast, it POSTs a structured JSON alert to every configured webhook URL (`.nexus/webhooks.json`). Fire-and-forget with a 5-second timeout; a slow webhook never blocks the scheduler loop. Payload includes metric, threshold, days remaining, slope, r², hostname, and a human-readable message.
- Added **API versioning**: `/api/v1/status` is now an alias for `/api/status` (and likewise for every endpoint). Consumers can pin to a version while the unversioned path continues to work.
- Added a **pre-built Grafana dashboard** (`grafana/nexus-dashboard.json`): a ready-to-import dashboard with panels for CPU/memory/disk trends, service counts, package updates, active findings, and stored observations — all consuming the `/metrics` Prometheus endpoint.
- Added **production systemd service units** (`systemd/nexus-serve.service`): hardened with `NoNewPrivileges`, `ProtectSystem=strict`, `PrivateTmp`, `IPAddressAllow=localhost`, and `Restart=on-failure`. Install with `systemctl enable nexus-serve`.
- Added **Architecture Decision Records** (`docs/adr.md`): four documented engineering decisions — SQLite for storage, OLS for forecasting, loopback-only for the web console, and hash-chain for audit integrity. Each ADR covers context, decision, rejected alternatives, and consequences.
- Added **webhook tests** (`tests/test_webhook.py`): structured payload verification, failed-webhook handling, config loading, and URL filtering.
- Added **data retention auto-cleanup** in the scheduler's `observe` action: after recording an observation, telemetry history is automatically pruned to the configured limit (500 by default), so the SQLite store never grows unbounded.

### Added — multi-host platform (final heroic)

- Added **multi-host agent architecture** (`nexus/agent/`): `nexus-agent --server http://central:8791` runs on remote hosts, collects the same read-only telemetry as the CLI, and POSTs structured JSON reports to the central server. Agents are push-only (no listening port), fire-and-forget with a configurable interval, and support free-form labels for environment/rack/role tagging. The server accepts reports via a single controlled `POST /api/report` ingestion endpoint (the only POST exception to the read-only 405 rule) and exposes them via `GET /api/agents`.
- Added **agent protocol specification** (`docs/agent-protocol.md`): documents the wire format, security model, storage schema, and design principles.
- Added a **Kubernetes Helm chart** (`helm/`): production-ready chart with Deployment (liveness + readiness probes, security context, resource limits), ConfigMap for NEXUS thresholds, Service, and optional ServiceMonitor for Prometheus Operator integration.
- Added `nexus-agent` CLI entry point in `pyproject.toml`.
- Added **agent tests** (`tests/test_agent.py`): collector payload structure, reporter send/retry, server-side report acceptance (200), invalid report rejection (400), non-report POST rejection (405), and agents listing.

## [previous] - 2026-11-28

- Added a **Prometheus `/metrics` endpoint** (`nexus/server/metrics.py`): the web console now exports every gauge — CPU, memory, disk, service counts, package updates, findings, observations — in standard text exposition format with `HELP` and `TYPE` blocks. Grafana and any OpenMetrics scraper can consume NEXUS with zero adapters.
- Added **hash-chain audit integrity** (`nexus/audit/integrity.py`): every audit entry's SHA-256 is linked to its predecessor, making silent tampering detectable. `verify_chain` recomputes the full chain and `build_chain_hashes` produces verifiable links. Includes a property-based test that verifies tampering at any position is always detected (50 trials with randomized chain lengths and tamper positions).
- Added **sparkline trend charts** in the web console: canvas-rendered CPU/memory/disk lines over persisted observations, drawn entirely in vanilla JS with no external chart library.
- Added **performance benchmark tests** (`tests/test_benchmark.py`): every endpoint must respond within a 100ms budget (generous for CI runners), and the TTL cache is proven to reduce three sequential requests to exactly one collector invocation. These tests serve as regression guards: if a future change slows any endpoint, CI catches it immediately.
- Added **metrics endpoint tests** (`tests/test_metrics.py`): verifies the Prometheus format, content-type, and that all gauges are present.
- Added **integrity tests** (`tests/test_integrity.py`): chain verification, tamper detection, missing entry detection, determinism, and property-based tampering with randomized inputs.

## [1.0.0a1] - 2026-11-28

- Added **rate limiting** on the web console (`nexus/server/ratelimit.py`): a thread-safe token bucket per client IP, configurable via `--rate` and `--burst`, returning HTTP 429 with a `Retry-After` header. The console is now safe against refresh storms even without the cache.
- Added an **OpenAPI 3.1 specification** (`docs/openapi.yaml`) documenting every JSON API endpoint, response shape, and authentication scheme.
- Added a **production Dockerfile** with multi-stage build, unprivileged runtime user, health check, and PySide6 pre-baked for the GUI.
- Added **shell completions** for bash and zsh (`completions/nexus.bash`, `completions/_nexus`).
- Added a **Makefile** with standard targets (`make help`, `make test`, `make lint`, `make typecheck`, `make coverage`, `make security`, `make verify`).
- Added **pre-commit hooks** configuration (`.pre-commit-config.yaml`) with ruff lint and whitespace/format checks.
- Added **property-based tests** for the forecasting math (`tests/test_forecast_property.py`): invariant checks across hundreds of generated input combinations verify that perfect lines are always predicted exactly, declining/flat lines never produce forecasts, r² is always in [0,1], min-samples and horizon gates are always respected, and noisy series below the fit quality gate are always rejected.
- Added **rate limiter tests** (`tests/test_ratelimit.py`): burst behaviour, time-based refill, client isolation, retry-after, and config validation.
- Added **mypy type checking** configuration in `pyproject.toml` with a dedicated CI job (non-GUI modules, `disallow_untyped_defs`).
- Added **coverage measurement** with an 80% threshold in a dedicated CI job (`coverage report --fail-under=80`).
- Added **security auditing** (`pip-audit`) as a dedicated CI job scanning all dependencies for known CVEs.
- CI now runs **5 parallel quality gates**: lint, typecheck, coverage, security, and the 3-version test matrix.
- Version **1.0.0a1** — signaling readiness for a stable 1.0.

## [0.7.0a1] - 2026-11-28

- Added a SQLite storage layer (`nexus/storage.py`): WAL-journaled, always-closed connections and a generic legacy-JSONL migrator. The default telemetry, service-audit, and scheduler-audit stores now live in `.nexus/observations.db`, `.nexus/audit.db`, and `.nexus/scheduler-audit.db`; legacy `.jsonl` files are imported exactly once on first use and renamed to `*.jsonl.migrated` so no history is ever lost. Explicit `.jsonl` paths keep working for tests and exports.
- Added the incident lifecycle (`nexus incident ack|resolve|open|list [--note]`): incidents move through open → acknowledged → resolved in `.nexus/incidents.db`, and every diagnose surface (CLI, JSON, standalone command, web console) reports `lifecycle_status` next to the evidence. Managing an incident never touches the system; it records the operator's decision next to it.
- Forecast credibility now ships with statistics: a 95% confidence interval on the predicted crossing day (via the slope standard error) and a short-term EWMA momentum companion to the OLS slope. The point estimate is unchanged; the range is honest about uncertainty.
- Added headless GUI logic tests: the GUI's text builders moved into Qt-free `nexus.gui.text` and are covered by display-less tests; `nexus.gui.pages` keeps re-exporting them for compatibility.
- Added `examples/plugins/disk_quoter.py`: a complete, contract-tested example plugin (manifest + register) demonstrating the versioned plugin API from the outside.
- Packaging maturity: PyPI metadata (keywords, topical classifiers, project URLs), a `Build` GitHub Actions workflow that builds and twine-checks the sdist and wheel on every `v*` tag, and version 0.7.0a1.

### Safety

- The SQLite layer is strictly local storage; no network, no telemetry egress changes.
- Incident lifecycle updates are bookkeeping only — they never mutate services, packages, or files.
- The confidence-interval math adds honesty, not authority: a wider range is shown as a range, never as a stronger claim.

## [0.6.0a1] - 2026-11-28

### Added — predictive intelligence

- Added statistical capacity forecasting over persisted observations (`nexus/observability/forecast.py`): an ordinary least squares trend fit over `(days, value)` points with explicit credibility gates — minimum sample count, positive slope, fit quality (r²) above the configured minimum, and a threshold crossing inside the configured horizon. A forecast that cannot be trusted is not reported.
- `nexus diagnose` and `nexus-diagnose` now emit a `disk-capacity-forecast` diagnostic finding when the fitted disk trend credibly crosses the configured threshold, with matching read-only remediation guidance.
- `nexus-observe` now prints (and returns in JSON) gated capacity forecasts and informational z-scores for the latest readings. A spike is explicitly informational and never becomes a finding.
- Added a TOML configuration layer (`nexus/config.py`): doctor, trend, and forecast thresholds are documented defaults that can be overridden via an explicit path, the `NEXUS_CONFIG` environment variable, or `~/.config/nexus/config.toml`. Unknown keys and invalid value types are rejected loudly.
- Added the `observe` scheduler action: `nexus-scheduler add telemetry --action observe --every 3600` now records observations on a schedule and the job message — including desktop notifications — carries the capacity forecast, closing the telemetry → forecast → alert loop with zero new infrastructure.
- The web console gained a Forecast card fed by `/api/observations`, and `nexus watch` shows a FORECAST line when a credible crossing exists.

### Safety

- Forecasting reads persisted observations and never mutates anything; the predicted crossing is evidence, not permission.
- The credibility gates (samples, slope, r², horizon) are documented and configurable precisely so the platform does not cry wolf.
- All existing confirmation gates, dry-run behavior, and audit boundaries are unchanged.

## [0.5.0a1] - 2026-11-28

### Added

- Added `nexus serve` and the `nexus-serve` entry point: a local, read-only web console and JSON API built entirely on the standard library's `http.server`. The embedded single-file dashboard (no external assets, no CDN, no network egress) shows live status, health checks, findings, top processes, services, packages, and audit history, and it doubles as a machine-readable integration surface: `/api/status`, `/api/doctor`, `/api/diagnose`, `/api/services`, `/api/packages`, `/api/top`, `/api/history`, `/api/observations`, and `/api/health`.
- Added `nexus watch`: a live, read-only ANSI terminal dashboard with `--interval` and a scriptable `--once` frame mode. Every subsystem failure degrades into a visible error line instead of stopping the watch.
- Added a unified audit-history module (`nexus.history`) shared by the CLI, the scheduler, and the server, so all surfaces merge service-action and scheduler audit streams identically.
- Added a ruff quality gate: a pinned lint configuration in `pyproject.toml` (E, W, F, I, B, C4, UP, SIM, N, RET, A; long-line style deliberately exempted) plus a dedicated CI lint job. The repository passes it cleanly.
- The web console degrades per section: when an individual collector fails, that card shows an explicit unavailable state and the header counts section errors instead of blanking the whole page.
- Windows read-only telemetry support: memory via `GlobalMemoryStatusEx`, CPU utilization via `GetSystemTimes` sampling, disk via the system drive, interface counters via `GetIfTable`, processes via `tasklist` (per-process CPU is reported as `n/a` and samples are ranked by memory), and services via `sc.exe` — all through the Python standard library. Mutations remain Linux-only and fail closed; the doctor platform check accepts Linux and Windows telemetry hosts.

### Fixed

- `nexus service <action>` now reports a missing service-manager backend as a clean one-line error instead of an unhandled traceback.

### Server safety model

- The server binds to the loopback interface only by default; `--host` exists for deliberate expert exposure.
- Every endpoint is GET-only and routes to the exact same read-only collectors the CLI uses; the server has no code path that mutates services, packages, or files.
- POST, PUT, DELETE, and PATCH are rejected with 405 before routing; unknown paths return JSON 404.
- An optional `--token` guards every request (query parameter or bearer header) with constant-time comparison.
- A TTL cache (minimum one second) protects the host from refresh storms: bursts of dashboard polls trigger at most one collector run per window, and collection happens under a lock.

## [0.4.0a1] - 2026-11-28

### Added

- Added `nexus top`: a read-only process-table view (`ps`) with the busiest processes by CPU and by memory, text and `--json` output, and a `--limit` option. It needs no Linux telemetry beyond `ps`, so it also works inside WSL-like environments.
- `nexus diagnose` and `nexus-diagnose` now attach live process-table evidence (`process_evidence`) automatically when findings concern memory or CPU pressure, so the likely offenders are printed alongside the finding instead of only being proposed as a shell command.
- `nexus history` is now a unified audit view across service actions and scheduled executions, with `--json`, `--source service|scheduler|all`, and chronological merging.
- Added `nexus-observe prune --keep N [--dry-run]` to bound the size of the local observation history with an atomic rewrite.
- Every CLI entry point now supports `--version` (`nexus`, `nexus-scheduler`, `nexus-observe`, `nexus-diagnose`, `nexus-summary`, `nexus-plugins`, `nexus-capture`).

### Reliability

- All JSONL readers (observations, service audit, scheduler audit, capture sessions) now tolerate partially written or corrupt lines instead of losing the entire history.
- `ScheduleStore` now writes schedules atomically (temporary file + rename), reports unreadable schedule files through a clear `ScheduleStoreError` instead of a traceback, and skips single malformed job entries without disabling the remaining schedule.
- The scheduler engine isolates job failures: one job that raises no longer stops the remaining jobs, its failure is audited like any other result, and the daemon loop keeps running through per-iteration errors.
- `nexus-summary` degrades gracefully when scheduler state is unreadable and reports it as a note.
- The systemd inspection runner now uses a 30-second timeout so a hung `systemctl` cannot block NEXUS indefinitely.

### Safety

- `nexus top` and the new diagnose evidence are strictly read-only `ps` output; no process is signaled or changed.
- `nexus-observe prune` only rewrites the local NEXUS telemetry file; it never touches system state.
- Job failure isolation records the failure in the same audit trail as successes; failures are visible, not silent.
- Existing confirmation gates, dry-run behavior, and audit boundaries are unchanged.

## [0.3.0a1] - 2026-11-28

### Added

- `nexus doctor` now performs an explicit CPU-load health check alongside the platform, Python, memory, disk, and network checks.
- `nexus diagnose` and `nexus-diagnose` now incorporate persisted observation history: persistent memory, disk, and CPU trends become first-class diagnostic findings (`memory-pressure-trend`, `disk-pressure-trend`, `cpu-load-trend`) with matching read-only remediation proposals and incident grouping.
- Diagnostic JSON output now reports `observations_analyzed` so consumers can see how much historical evidence was used.
- `nexus automate` gained `--json` for machine-readable rule and proposal output.
- `nexus packages` inspection now uses the detected native package backend (pacman, apt, dnf/yum, zypper, and others) instead of assuming pacman, and reports the detected manager in text and JSON output.
- `nexus-summary` and scheduled `packages` jobs now use the detected package backend and degrade gracefully with explicit notes when a subsystem is unavailable.
- Unsupported platforms now fail with a clear, actionable message instead of a raw traceback when Linux telemetry sources are missing (`SensorError` boundary in `collect_snapshot` and every CLI entry point).

### Fixed

- The portable dnf/yum update parser never matched real `check-update` output; it now parses the actual three-column layout (package.arch, available version, repository) and stops at the "Obsoleting Packages" section.
- The zypper update parser required a numeric status column that never occurs in real `zypper list-updates` tables and misread the remaining columns; it now follows the documented `S | Repository | Name | Current Version | Available Version | Arch` layout.
- Unexpected package-manager exit codes now raise an explicit error instead of being silently interpreted as "no updates".
- Service inspection now wraps a missing or unlaunchable `systemctl` as a clean `SystemdError` (text and JSON) instead of a raw traceback.
- Package version metadata now matches `pyproject.toml` (0.3.0a1) across the package and the GUI.

### Safety

- Trend-aware diagnosis is evidence-only: diagnose commands read persisted observations and never write them.
- All diagnosis output remains read-only; trend remediation proposals are planning-only and never execute commands.
- Subsystem failures remain visible as collection errors or summary notes instead of being treated as healthy state.
- Existing confirmation gates, dry-run behavior, and audit boundaries are unchanged.

## [Unreleased] - 2026-09-17

### Project status

- Marked the current NEXUS implementation as a completed portfolio/learning milestone.
- Documented the project as intentionally entering a light maintenance state rather than continuing indefinite feature expansion.
- Kept the full Portal → PipeWire frame recorder explicitly deferred until it can be implemented and validated without weakening the privacy and fail-closed safety model.

### Added

- Added capability-based Linux distribution detection from `/etc/os-release`.
- Added native package-manager detection for pacman, apt, dnf, yum, zypper, apk, xbps, and eopkg.
- Added explicit Debian-family mappings for Pardus, Kali Linux, and Parrot OS.
- Added portable package-update inspection that conservatively parses supported native managers.
- Added native service-manager command mapping for systemd, OpenRC, runit, s6-rc, and dinit.
- Added distribution-agnostic platform documentation and explicit fail-closed behavior for unsupported capabilities.
- Added a privacy-first design specification for an opt-in local screen activity recorder, including visible state, local-only storage, retention controls, and a Wayland/XDG Desktop Portal strategy.
- Added a native system-wide installer that places NEXUS under `/usr/local` and exposes commands directly on `PATH`, without a repository-local venv or pipx environment.
- Added the first screen-capture lifecycle foundation: explicit policy gate, persistent local session metadata, state machine, backend interface, and `nexus-capture` CLI.
- Added a Wayland/XDG Desktop Portal capability backend that probes the user-session portal without starting a capture.
- Added compatibility tests covering Pardus, Ubuntu, Fedora, Kali, Parrot, and CachyOS package-manager selection.

### User value

- NEXUS core functionality no longer depends on CachyOS or Arch Linux.
- Common Linux distributions can use the same application when a supported native capability is present.
- Unknown distributions remain usable for telemetry and diagnosis instead of being rejected by a distro allow-list.
- End users can run NEXUS as a normal system command without activating the repository's development virtual environment.
- The screen activity roadmap has a testable lifecycle and Wayland capability boundary before platform-specific frame recording is introduced.
- The final documentation now makes the project's scope and deliberate stopping point explicit.

### Fixed

- Package command-runner injection is resolved at call time, avoiding import-time default binding and making tests deterministic.
- Portable package parsing was hardened for apt update output and other native-manager formats.
- Fixed whitespace normalization in the apt current-version parser so CI fixtures produce clean package versions.
- Service-name validation is now backend-aware: systemd retains its `.service` unit contract while other supported service managers can use native service names.
- Cross-distro tests explicitly inject package and service backends instead of depending on the GitHub Actions host.
- Usage and screen-capture documentation now distinguish capability coverage from full end-to-end feature support.

### Safety

- Distribution detection never executes a command.
- Package and service operations use native backends rather than guessed commands.
- Unsupported package/service capabilities fail closed; NEXUS does not invent a mutation command.
- Existing confirmation gates, dry-run behavior, and audit boundaries remain unchanged.
- Screen capture is disabled by default and the current backend refuses to claim recording until an approved PipeWire recorder exists.
- Screen activity is designed with no hidden activation, no remote activation path, no network upload, and no permission bypass.
- Screen recordings are treated as sensitive local data because they may contain credentials or private content.

## [Previous Unreleased]

### Added

- Added a unified operational summary that combines health, host telemetry, failed services, package updates, and scheduler state into one read-only view.
- Added `nexus-summary` with human-readable and `--json` output for quick operational triage.
- Added `nexus-scheduler install` to generate a user-level systemd service from the active Python environment.
- Added explicit `nexus-scheduler install --enable` support for deliberate service activation.
- Added the GUI Incident & Remediation Center for evidence-first incident investigation and explainable planning.
- Added a dependency-free historical telemetry chart for CPU, memory, and disk observations.
- Added the v0.6 plugin runtime with API-versioned manifests, deterministic entry-point discovery, and capability registration.
- Added `nexus-plugins` and `nexus-plugins --json` for plugin inspection.
- Added the v1 policy-gated automation platform with named action registration, dry-run execution, confirmation boundaries, and platform audit logging.

### Fixed

- Historical trend findings now use an explicit deterministic metric order.
- Failed-service diagnostic evidence now includes the exact systemd unit name.

### Safety

- Diagnostic collection failures are surfaced as evidence rather than triggering automatic changes.
- Remediation proposals are planning-only.
- Plugin registrations are named and capability-scoped; the plugin API provides no arbitrary shell interface.
- Automation defaults to dry-run and requires explicit confirmation for registered mutating actions.
