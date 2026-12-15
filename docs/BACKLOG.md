# Known limitations and engineering backlog

This page tracks unresolved improvements to BetterPaws. Production runs on GKE Autopilot; see [DEPLOY_K8S.md](../DEPLOY_K8S.md) for deployment and [TESTING.md](TESTING.md) for verification. Current release status is recorded in GitHub Actions rather than maintained as a duplicate mutable table here.

## Application and data integrity

- Seeded demo households are protected from care-team, profile and photo changes (`app/demo.py`), but notes, confirmations, reports, Ask conversations and group posts made by demo visitors still accumulate in shared data. Consider isolated per-visitor demo sessions or a controlled recovery mechanism.
- Reported group messages are hidden immediately with no moderation review or record of who reported them; a moderation queue would need a schema change.
- Ask now uses the selected pet's record and the knowledge base covers appetite and water tracking, home care of a sick cat, a shared health diary and vet-visit notes ([ASK_EVALUATION.md](ASK_EVALUATION.md)). Remaining: the scope classifier refuses most questions that name the pet ("Is Mimi drinking a normal amount?" gets "I can't diagnose your pet" before a useful answer), which needs reviewed training examples rather than a prompt change; IRIS stage definitions are not in the library; report evidence grounding is unchanged.
- Extend the agent evaluation to assess clarification wording, conflicting observations, attribute values, date resolution and actual speech transcripts. Clarification triggering was not reproduced in the final exploratory test; the correction path worked.
- Retain historical PDFs as generated; any optional migration to numbered evidence would require a deliberate compatibility plan.

## Reliability and operations

- Strengthen post-deployment checks with meaningful response assertions and dedicated isolated test identities. Existing smoke tests check basic HTTP functionality; avoid contaminating shared demo accounts.
- Measure concurrent visitor load and establish appropriate replica counts or application autoscaling for frontend, API and RAG. ChromaDB must remain single-replica under the current storage design.
- Decouple ChromaDB index persistence from its container image and document or automate validated knowledge-base recovery.
- Evaluate Cloud SQL backup and point-in-time recovery requirements and reduce standing infrastructure cost. Review retirement of the stale Cloud Run fallback only after confirming recovery options.
- Improve deployment cleanup error handling, narrow Docker build contexts and minimize migration-job environment variables.

## ML and evaluation

- Exercise the new-data retraining path on a reviewed dataset update without changing the held-out sets or weakening the gate.
- Review synthetic scope labels, collect appropriate independent examples and quantify uncertainty in reported metrics. Mixed-intent requests and emergency precedence deserve particular evaluation.
- Expand the retrieval evaluation, test faithfulness of generated answers and measure fallback quality.
- Expand the Record & Reconcile evaluation with independent cases, real transcription inputs and appropriate data governance.

Detailed experimental findings are preserved in [AGENT_EVALUATION.md](AGENT_EVALUATION.md), [BACKLOG_AGENT.md](BACKLOG_AGENT.md), [BACKLOG_SCOPE.md](BACKLOG_SCOPE.md), [the classifier final evaluation](../src/model-training/FINAL_EVALUATION.md) and [workflow results](../src/workflow/RAG_RESULTS.md). Those research notes may describe earlier implementations; verify against current code before acting on them.
