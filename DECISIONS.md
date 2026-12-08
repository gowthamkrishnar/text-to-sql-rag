# Decisions log (LangChain + LangGraph + RBAC upgrade)

One line each: decision, then why.

## Setup
- Committed the pending, tested query-efficiency work as the branch's first commit (`be9d0ee`) before Phase 1, so each phase commit only holds that phase's changes; paper files, benchmark result JSONs, `docs/report`, `docs/review2` and `Claude outputs/` were left uncommitted and untouched because they are the student's own work in progress and saved results must not change.
- New code lives in `backend/app/lc/` (LangChain/LangGraph) and `backend/app/security/` (RBAC), next to the old services, so the old pipeline (`POST /api/query`) keeps running unchanged and both can be compared.
