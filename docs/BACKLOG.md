# Known limitations and engineering backlog

This page tracks unresolved improvements to BetterPaws. Production runs on GKE Autopilot; see [DEPLOY_K8S.md](../DEPLOY_K8S.md) for deployment and [TESTING.md](TESTING.md) for verification. Current release status is recorded in GitHub Actions rather than maintained as a duplicate mutable table here.

## Application and data integrity

- Require a signed-in session for `GET /api/groups/{group_id}/messages` and `POST /api/groups/messages/{msg_id}/report`. Both currently respond without authentication (posting already requires membership), so group discussions are readable, and messages can be hidden by flagging, by anyone who knows a group id or message id.
- Protect seeded demo households from destructive membership changes or provide isolated per-visitor demo sessions and a controlled recovery mechanism. Shared demo data is currently mutable.
- Add API-side validation for inverted report date ranges and a clear empty-state action for users without a pet.
- Improve report and Ask evidence grounding and expand knowledge coverage for owner-language questions, including appetite tracking and caregiver coordination.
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
