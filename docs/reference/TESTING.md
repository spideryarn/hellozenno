# Testing Overview

Use this page as the entry point for testing documentation.

- Frontend: `../../frontend/docs/FRONTEND_TESTING.md`
- Backend: `../../backend/docs/BACKEND_TESTING.md`

Principles:
- Prefer a lean set of high-value integration tests over many low-signal unit tests.
- A preference, not a rule: "In general, I'd rather have fewer, harder tests" (Greg, 2026-12-24). Where you can, run the real code and fake only the outside server. See [IDEAS.md](IDEAS.md#4-fewer-harder-tests) for where to start.
- Avoid external service calls in tests; use fixtures/mocks.
- Keep tests fast, reliable, and aligned with current behavior.


