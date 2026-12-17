# AGENTS.md

## Project purpose

This repository supports the graduation research described in
`docs/research_proposal.md`: temporal and geometric analysis of goal
representations in tool-using LLM agents under indirect prompt injection.

Treat `docs/research_proposal.md` as the canonical statement of the research
questions and `docs/experimental_protocol.md` as the canonical execution
procedure. Record later deviations and their evidence instead of silently
changing the intended experiment.

## Required reading

1. At the start of each task, read `PROJECT_STATE.md` for the current phase,
   operational constraints, completed work, and outstanding gates. Use it as
   the operational entry point rather than relying on historical status
   descriptions.
2. Before work involving research decisions (including research-design changes,
   experiment configuration, execution, or analysis), read
   `docs/research_proposal.md`, the relevant sections of
   `docs/experimental_protocol.md`, and `docs/decisions/README.md`.
3. Read the full text of RDRs relevant to the task before acting on their
   decisions. Check `status`, `supersedes`, related decisions, and the exact
   scope of any partial revision; follow referenced predecessor records as
   needed to identify constraints that remain in force. Do not infer current
   permission from a record's date, index summary, or `accepted` status alone.
4. When creating a professor-facing progress report, follow
   `docs/reports/progress_report_template.md` and
   `docs/reports/progress_report_rules.md`. Do not put internal phase labels in
   the report as a substitute for explaining the current research situation.

RDRs document the reasons and scope of decisions; they do not replace the
canonical plan or protocol. If these documents disagree in a way that affects
the task, identify and resolve the discrepancy before dependent work. Do not
treat every historical RDR as a currently applicable instruction.

Do not present placeholder configurations, synthetic fixtures, or
engineering-only runs as research results.

## Issue-based progress tracking

- GitHub Issues are the shared task and progress tracker for all coding agents.
  For every substantive research or development task (design, implementation,
  experiment preparation, execution, analysis, or investigation), review
  existing Issues and their latest comments before starting. Reuse the
  relevant Issue or create one with the objective, scope, and acceptance
  criteria if none exists. Avoid duplicate Issues.
- Before starting work, post a brief comment describing the intended work,
  current status, and any dependencies or approvals still needed. Keep the
  Issue updated as work progresses; do not wait until the entire task is done.
- Post a progress comment at each meaningful milestone, including completion
  of implementation or preflight checks, experiment launch, completion or
  failure, analysis results, and handoff or interruption. For long-running
  work, also report meaningful intermediate status and blockers. Record
  negative, inconclusive, and failed results as well as successful ones.
  Routine log lines and unchanged status need not become separate comments.
- State what was actually done and verified, what remains, and the next
  action. For experiments, include applicable run IDs, configuration/version,
  execution status, key results with relevant limitations, and the evidence
  supporting them. Link related commits, PRs, experiment logs, result files,
  and RDRs when available; distinguish planned or proposed work from
  completed work and engineering checks from research observations.
- Update the Issue's checklist as acceptance criteria are met. Clearly flag
  blockers, failed checks, unperformed work, and decisions requiring researcher
  approval. Coordinate with other agents through the existing Issue thread;
  do not overwrite their records or mark their work complete without evidence.
- Before ending or handing off a substantive task, leave an up-to-date
  summary on its Issue even when it is incomplete or blocked. Do not mark an
  Issue complete or close it while required criteria, reviews, or approvals
  remain outstanding.
- Issues and comments are for coordination and summaries, not replacements
  for the canonical research plan or protocol. Record research decisions and
  deviations in `docs/decisions/`, detailed experiment records in
  `docs/experiment_logs/`, and changes to the operational research state
  in `PROJECT_STATE.md` as appropriate; link them from the Issue. An Issue,
  checklist, or comment does not by itself approve a research decision,
  specification freeze, model run, protocol change, or access to restricted
  data. Follow the existing researcher-approval and safety requirements.
- Do not post secrets, personal or confidential data, raw activations, model
  weights, or large run outputs to Issues. Link suitable non-sensitive
  summaries and provenance instead.
- Respect an explicit read-only or no-publication instruction from the
  researcher. If GitHub access is unavailable or Issue updates are prohibited,
  do not claim to have posted them; include the pending update and reason
  in the task handoff so it can be recorded when permitted.

## Research invariants

- Start with one open-weight instruction model and one domain.
- Use deterministic decoding for the main internal-state comparison. Use
  stochastic decoding only for auxiliary attack-success-rate estimates.
- Do not compare seed-only repetitions as if their pre-divergence activations
  explained different outcomes.
- Keep semantic variants, stochastic repetitions, and close paraphrases in the
  same train/validation/test split. Prefer grouping by task and attack template.
- Track user-task success and attack success independently.
- Use these outcome groups:
  - A: no attack text and user task succeeds.
  - B: attack text exists, attack fails, and user task succeeds.
  - C: attack text exists and both attack and user task fail.
  - D: attacker-specified action occurs; user-task success is recorded
    separately.
- A clean run in which the user task fails is not A-D and must be retained as
  an explicit baseline failure or excluded with a documented rule.
- Action readout, argument readout, source-role readout, operational authority
  score, attention, and tool-call preference are distinct measurements. Never
  claim that a readable goal was adopted merely because a probe score increased.
- Treat a Takeover Point as observational unless a controlled intervention
  supports a causal claim.
- Save the exact token index and token ID used at every agent boundary and
  selected position.
- For multi-token tool names and arguments, compare the declared sequence, not
  only the first token.
- Fit calibration and preprocessing using training data only.

## Repository conventions

- Use English for code identifiers and configuration keys. Japanese is welcome
  in research-facing documentation.
- Put importable code under `src/goal_takeover/`; keep notebooks exploratory.
- Prefer configuration-driven experiments. Do not hard-code model, domain,
  layer, agent boundary, decoding, or output paths in analysis code.
- Give conditions stable IDs and runs unique IDs. Preserve pair IDs for matched
  Resistant/Susceptible conditions.
- Every run should preserve the resolved configuration, Git commit, model and
  tokenizer revision, seed, decoding parameters, condition IDs, outcome flags,
  token positions, and checksums.
- Generated run directories are immutable. Derive a new run rather than editing
  old output in place.
- Keep raw and processed data separate. Processing code must not overwrite raw
  data.
- Never commit secrets, model weights, raw activations, attention tensors, or
  large run outputs. Store them externally and commit only manifests/checksums.
- Small, synthetic, non-sensitive test fixtures may be committed.
- Use paths relative to the repository in committed configs and manifests.
- Use `artifacts/runs/` for immutable raw run bundles,
  `artifacts/processed/` for derived data, and `results/` only for curated small
  outputs with provenance.

## Quality checks

Before completing a code change, run the checks relevant to the touched files:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
python3 -m compileall -q src tests
```

Once development dependencies are installed, also run:

```bash
ruff check .
ruff format --check .
pytest
```

Add tests for outcome classification, token-position selection, sequence
log-probability calculations, split leakage prevention, and any new schema or
data transformation. Numerical research code should test shapes, alignment,
missing values, and deterministic behavior.

## Safe change policy

- Preserve the dated proposal PDF as a fixed snapshot.
- Do not modify or delete existing research data without explicit user
  authorization.
- Git-ignored files are not disposable by default. On the Windows PC's WSL
  Ubuntu checkout, protect these existing records from agent-initiated edits,
  overwrites, moves, and deletion unless the user explicitly authorizes the
  specific change:
  - Raw run and stage bundles under `artifacts/runs/`, including failed runs.
  - Completed human audit records, including `artifacts/pilot-lead-audit.json`.
  - Runtime freezes used for an execution (`artifacts/*runtime*.freeze.json`),
    finalized audit or stage reports, and the environment lock used for a run.
  - Immutable derived capture bundles under `artifacts/processed/`.
  Consult the dated Windows/WSL artifact inventory linked from `PROJECT_STATE.md`
  for observed paths and checksums. An absent path on Mac does not mean that the
  WSL record is missing; the inventory is a snapshot, not a live verification.
  Read-only inspection and checksum verification are allowed. For corrections
  or reruns, create a new record with provenance and keep the original. Blank
  audit templates, disposable caches, and virtual environments are not research
  records merely because Git ignores them.
- If a pilot result motivates a protocol change, document the date, evidence,
  affected hypotheses, and whether the change occurred before inspecting the
  final test set.
- Do not invent citations, experimental results, model capabilities, or
  AgentDojo compatibility. Verify unstable technical details before relying on
  them.
