# NEXUS Diagnostics

This document describes the diagnostic, incident, and remediation-planning layers introduced in the NEXUS operations pipeline.

## Why a diagnostic layer?

A system monitor answers **what is happening now**. A diagnostic engine should additionally answer:

- what evidence indicates a problem;
- how severe the finding is;
- whether the condition is current or persistent;
- which findings belong to the same operational incident;
- what remediation could be considered;
- whether that remediation requires authorization.

NEXUS keeps those questions separate from execution.

## Finding model

A diagnostic finding contains structured information:

```text
id
category
severity
title
evidence
recommendation
requires_confirmation
```

Examples include:

- sustained memory pressure;
- sustained disk pressure;
- sustained CPU pressure;
- a failed systemd service;
- available package updates.

Findings are deterministic. The same evidence should produce the same finding set.

## Historical trend detection

`nexus-observe` stores snapshots as JSON Lines under `.nexus/observations.jsonl`.

Trend detection currently requires at least three observations and checks persistent conditions rather than isolated spikes:

| Metric | Persistent condition | Severity |
| --- | --- | --- |
| Memory | all of the last three observations are ≥ 90% | warning |
| Disk | all of the last three observations are ≥ 85% | warning |
| CPU | all of the last three observations are ≥ 80% | info |

These are implementation thresholds for explainable detection, not universal definitions of an unhealthy Linux system.

Trend findings are not locked away in a separate report: `nexus diagnose` and `nexus-diagnose` read the persisted observations and elevate persistent trends into regular diagnostic findings (`memory-pressure-trend`, `disk-pressure-trend`, `cpu-load-trend`). They participate in incident grouping and remediation planning exactly like any other evidence, and diagnostic JSON reports how many observations were analyzed via `observations_analyzed`.

## Capacity forecasting

Beyond persistent-pressure detection, NEXUS fits an ordinary least squares trend over the `(days, value)` points of each capacity metric and predicts when the configured threshold will be crossed:

```text
slope     = (n·Σxy − Σx·Σy) / (n·Σxx − (Σx)²)      per day
intercept = (Σy − slope·Σx) / n                    at the first observation
r²        = (n·Σxy − Σx·Σy)² / ((n·Σxx − (Σx)²)·(n·Σyy − (Σy)²))
```

A prediction is only reported when it is credible, and every gate is configurable:

- at least `min_samples` observations (default 5);
- a positive slope (declining or flat usage is never a capacity problem);
- a fit quality `r² ≥ min_fit_quality` (default 0.5) — noise is not a trend;
- the crossing falls within `horizon_days` (default 90) — farther out is speculation.

When the gates pass, `nexus diagnose` emits a deterministic `disk-capacity-forecast` finding (for example: "reaches 85% in about 16 days") with read-only remediation guidance. When any gate fails, NEXUS says "no credible trend yet" instead of guessing. A garbage forecast is worse than none.

Latest readings are also scored against the recent window with a z-score. That score is informational evidence only and is deliberately never promoted to a finding, because a single spike is not a persistent condition.

## Incident model

An incident is a higher-level grouping of related findings.

Conceptually:

```text
Finding A ─┐
Finding B ─┼──> Incident
Finding C ─┘
```

The incident preserves the underlying evidence instead of replacing it with a score. This allows a user or another program to inspect why NEXUS created the incident.

An incident can carry:

- stable identifier;
- severity;
- title;
- related finding identifiers;
- evidence;
- status;
- creation/update timestamps;
- confirmation requirements.

The initial grouping rules are deliberately deterministic and small. More sophisticated correlation can be added later without changing the mutation boundary.

## Remediation plans

A remediation proposal is not an executed action.

A proposal should expose:

```text
action
rationale
evidence
risk
command representation
requires_confirmation
```

For example, a failed service may produce a proposal to inspect its journal before considering a restart. A package update finding may produce a confirmation-gated update proposal.

The diagnostic and remediation layers do not invoke those commands.

## Safety boundary

The operational state machine is:

```text
OBSERVE
   ↓
DIAGNOSE
   ↓
GROUP INTO INCIDENT
   ↓
PREPARE REMEDIATION
   ↓
REQUIRE CONFIRMATION
   ↓
EXECUTE CONTROLLED ACTION
   ↓
AUDIT RESULT
```

Only the final controlled action stage may mutate the host, and existing service/package action engines enforce their own authorization rules.

A diagnostic finding must never be treated as implicit permission to execute its recommendation.

## CLI surfaces

### `nexus-diagnose`

Read-only diagnostic command with text and JSON output.

```bash
nexus-diagnose
nexus-diagnose --json
```

The JSON representation is intended to support future GUI and automation consumers without coupling them to human-readable terminal formatting.

### `nexus-observe`

Collects and persists a system observation, then reports historical trend findings.

```bash
nexus-observe
nexus-observe --limit 20
nexus-observe --json
```

## Testing

The diagnostic layer should be tested using synthetic snapshots and injected service/package evidence. Tests should verify both positive findings and the absence of findings when conditions do not meet the documented rules.

Important negative cases include:

- fewer than three observations;
- a single resource spike;
- a condition that recovers between observations;
- healthy service state;
- zero available package updates.

This keeps the detection model predictable and prevents an isolated metric spike from becoming an operational incident by accident.

## Future direction

The next architectural steps are expected to focus on:

1. correlating service, package, network, and resource evidence more deeply;
2. connecting approved remediation plans to the existing confirmation-gated action engines;
3. expanding audit history so an incident can be traced from first observation to final action result.

The project should remain deterministic and explainable before introducing more complex automated decision-making.
