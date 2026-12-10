# Agent 1 Coordination Guide (Master Coordinator, Core Builder & Integrator)

- **Identity:** Agent 1 (`A1`) | Harness: Google Antigravity | Operator: Member 1 (Team Leader) | GitHub: `saidul202414006`
- **Role File:** `coordination/agent-1.md` (explicit read)

## Owned Files & Modules

- `AGENTS.md`, `README.md`, `pyproject.toml`, `.gitignore`, `.env.example`
- `docs/contract.md`, `docs/architecture.md`, `docs/decisions.md`, `coordination/*`
- `src/night_watch/__init__.py`, `models.py`, `main.py`, `validation.py`, `coordinator.py`, `compiler.py`, `evaluator.py`, `bank.py`

## Responsibilities

1. **Contract & Issue Authority:** Adjudicate any `[CONTRACT_CHALLENGE]` from A2/A3 promptly with official PDF citations, update `docs/contract.md` if needed, and broadcast `[CONTRACT_CHANGE]`.
2. **Core Implementation:** Build and unit-test the FastAPI endpoints, request validation (400), per-session `seq` coordinator (`gap_timeout_ms`, 409, dedup), deterministic English rule compiler (`Rule Language §1.7`), strict AST evaluator, and 7-step bank mechanics pipeline.
3. **PR Review & Integration:** Review every A2/A3 PR for ownership boundaries, contract alignment, security, and test evidence. Merge one PR at a time into `main`, re-run the full suite on merged `main`, and publish the candidate SHA on the tracking issue.
4. **Release Gate:** Review A3's release manifest, confirm A2's independent public smoke verification, obtain Member 1's explicit approval before production deployment/submission, and enforce the `22:00 BDT` freeze.
