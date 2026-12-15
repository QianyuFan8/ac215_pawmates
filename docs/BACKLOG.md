# Known limitations and engineering backlog

This page tracks unresolved improvements to BetterPaws. Production runs on GKE Autopilot; see [DEPLOY_K8S.md](../DEPLOY_K8S.md) for deployment and [TESTING.md](TESTING.md) for verification. Current release status is recorded in GitHub Actions rather than maintained as a duplicate mutable table here.

## Resolved

These were open earlier and are now addressed in the code; the tests named are where each is checked.

- **Group endpoint authorization.** Every group route requires a signed-in user. Posting requires membership (403 otherwise), and reporting an unknown or already hidden message is a 404 (`api-service/tests/test_groups_demo.py`).
- **Demo household protection.** The seeded caregivers of a demo pet cannot be removed or have their access changed, and the pet's details and photo cannot be edited; the shared demo accounts only see their seeded cases (`app/demo.py`, `tests/test_groups_demo.py`, `tests/integration/test_demo_protection_db.py`).
- **Report date ranges.** The API rejects an inverted range with 422, and the app checks it before sending.
- **Ask grounding and coverage.** Ask uses the selected pet's record, kept apart from cited library facts. The library now covers appetite and water tracking, home care of a sick cat, a shared health diary and notes for the vet ([ASK_EVALUATION.md](ASK_EVALUATION.md)).
- **Report evidence.** Each caregiver message has one citation number shared by the report, preview and PDF.
- **Automatic retraining.** The CI path (retrain, gate, versioned publish, approval, deployment) ran end to end on `main` on 2026-12-13 ([run 49167568360](https://github.com/QianyuFan8/ac215_pawmates/actions/runs/49167568360)), triggered by a training-code change.

## Remaining: application and data integrity

- Seeded demo households are protected from care-team, profile and photo changes (`app/demo.py`), but notes, confirmations, reports, Ask conversations and group posts made by demo visitors still accumulate in shared data. Consider isolated per-visitor demo sessions or a controlled recovery mechanism.
- Reported group messages are hidden immediately with no moderation review or record of who reported them; a moderation queue would need a schema change.
- Ask: the scope classifier refuses most questions that name the pet, so a useful personal answer is preceded by "I can't diagnose your pet". Fixing it needs reviewed training examples and a gated retrain, not a prompt change. The library has no IRIS stage definitions. The Ask evaluation is 27 team-written questions, one run each.
- Extend the agent evaluation to assess clarification wording, conflicting observations, attribute values, date resolution and actual speech transcripts. Clarification triggering was not reproduced in the final exploratory test; the correction path worked.
- Retain historical PDFs as generated; any optional migration to numbered evidence would require a deliberate compatibility plan.

## Remaining: reliability and operations

- Strengthen post-deployment checks with meaningful response assertions and dedicated isolated test identities. Existing smoke tests check basic HTTP functionality; avoid contaminating shared demo accounts.
- Measure concurrent visitor load and establish appropriate replica counts or application autoscaling for frontend, API and RAG. ChromaDB must remain single-replica under the current storage design.
- Decouple ChromaDB index persistence from its container image and document or automate validated knowledge-base recovery.
- Evaluate Cloud SQL backup and point-in-time recovery requirements and reduce standing infrastructure cost. Review retirement of the stale Cloud Run fallback only after confirming recovery options.
- Improve deployment cleanup error handling, narrow Docker build contexts and minimize migration-job environment variables.

## Remaining: ML and evaluation

- Demonstrate retraining triggered by a reviewed dataset update (`data/scope/`); only the training-code trigger has run on `main`. Do not change the held-out sets or weaken the gate.
- Review synthetic scope labels, collect appropriate independent examples and quantify uncertainty in reported metrics. Mixed-intent requests and emergency precedence deserve particular evaluation.
- Expand the retrieval evaluation, test faithfulness of generated answers and measure fallback quality.
- Expand the Record & Reconcile evaluation with independent cases, real transcription inputs and appropriate data governance.

Detailed experimental findings are preserved in [AGENT_EVALUATION.md](AGENT_EVALUATION.md), [BACKLOG_AGENT.md](BACKLOG_AGENT.md), [BACKLOG_SCOPE.md](BACKLOG_SCOPE.md), [the classifier final evaluation](../src/model-training/FINAL_EVALUATION.md) and [workflow results](../src/workflow/RAG_RESULTS.md). Those research notes may describe earlier implementations; verify against current code before acting on them.
