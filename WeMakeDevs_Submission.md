# WeMakeDevs × Flagsmith Hackathon — Track 02 Submission

- **Project Name:** FlagRewind
- **Track:** Track 02 — AI Agents & Feature Flags
- **Repository:** https://github.com/Shashankcodelover/flagrewind
- **Live Demo (Read-Only Showcase):** https://flagrewind.shashankshashi831431.workers.dev
- **Demo Video (Direct MP4):** https://github.com/ULLAS-7/flagrewind/releases/download/demo-v1/flagrewind-demo.mp4
- **Demo Video (GitHub Blob):** https://github.com/ULLAS-7/flagrewind/blob/main/demo/flagrewind-demo.mp4

---

## One-Line Pitch
When checkout breaks at 2 a.m., FlagRewind identifies which Flagsmith change caused the incident, prepares the exact deterministic inverse rollback, waits for typed human approval, applies the revert, and verifies recovery.

## Problem & Closed-Loop Solution
During production incidents, on-call engineers manually scan Flagsmith audit logs, guess which toggle or remote-config edit caused an error spike, look up the prior value, and revert under pressure. FlagRewind automates investigation while keeping a strict human-in-the-loop gate:

`detect -> investigate -> rank suspects -> plan inverse (dry run) -> HUMAN APPROVAL -> execute -> verify -> report`

## Autonomy Contract & Safety (Enforced in Code)
- **Does alone:** Polls Flagsmith Admin API (`/api/v1/`), verifies HMAC-SHA256 webhooks (`401` on invalid / `200` on valid), diffs state snapshots (`AuditPoller` for Flagsmith Cloud Free tier where `/audit/` count is `0`), reads metrics/error dimensions, ranks suspects, drafts deterministic inverse plans, and writes redacted audit JSONL + Markdown reports.
- **Asks first:** Every Flagsmith write (`apply`, `undo`, next-suspect) requires an exact interactive typed phrase (`apply <plan_id> option <n>`) in `approval.py` plus state-drift precondition verification in `executor.py`.
- **Advisory-only LLM:** The LLM (`gemini-flash-lite-latest`) has zero Flagsmith API write tools, receives evidence inside `<UNTRUSTED_EVIDENCE_JSON>` tags, and only re-ranks suspects. Deterministic rules make all binding decisions.
- **Unapproved writes:** `0` across all runs.

## Verified Results & Honest Limitations
- **Live Flagsmith Cloud E2E Proof (`n=1`, Scenario `S01`):**
  - Alert → plan ready: `12.406s`
  - Alert → revert applied (automated approval script): `31.859s`
  - Alert → verified recovery (`3` consecutive `<5%` error windows): `81.046s`
  - Observed error rates: `[0.0831, 0.0968, 0.07, 0.048, 0.0, 0.0]`
  - Unapproved writes: `0`
- **Live Flagsmith Cloud 14-Scenario Suite (`rules-only`, 10 Core `S01–S10` + 4 Frozen Held-Out `H01–H04` at tag `drills-heldout-v1`):**
  - `14/14` top-1 accuracy, `14/14` action correctness, `3/3` abstention accuracy, `1.8s` median alert → revert/advisory, `0` unapproved writes.
- **Advisory LLM vs. Rules Ablation (`n=14` synthetic):**
  - `rules-only`: `1.0` top-1 (`14/14`), `1.0` action correctness (`14/14`), `0` unapproved writes.
  - `llm (gemini-flash-lite-latest)`: `1.0` top-1 (`14/14`), `0.7857` action correctness (`11/14`; proposed `disable_for_segment` instead of `revert_change` on `S04`, `S05`, `H01`), `0` fallbacks, `4.11s` median latency, `0` unapproved writes.
- **Limitations:**
  - Uses synthetic traffic & fault injection in `demo_service/traffic.py`.
  - Flagsmith Cloud Free tier returns `0` for `/audit/` (`cloud_free_tier_audit_count: 0`), so live Cloud edits are captured via Admin API state-snapshot diff polling.
  - Automated E2E proof simulated the typed confirmation phrase; manual `n=3` baseline timing (`drills/results/manual_baseline_n3.json`) is pending operator recording.
