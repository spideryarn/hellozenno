# Backend Testing

See `../../frontend/docs/FRONTEND_TESTING.md` for frontend Playwright and Vitest guidance.

## Test Structure

The tests are organized into the following directories:

- `tests/backend/`: Tests for backend functionality (API, database models, utilities)
- `tests/frontend/`: Tests for frontend functionality (UI, user interactions)
- `tests/mocks/`: Mock objects and functions for testing
- `tests/fixtures/`: Test fixtures and sample data

## Test Environment Configuration

- Test configuration and environment variables are managed through `.env.testing` (gitignored, so each machine needs its own copy), e.g. `source .env.testing && pytest ...`
- Run tests from the repo root (e.g. `pytest backend/tests/backend/test_blah.py`), not from `backend/`. From `backend/`, `test_typescript_routes_match_flask_routes` cannot find the routes file and silently skips
- Safety checks ensure we only connect to test databases (names must end with `_test`)
- Test client/configuration/database, setup & teardown, fixtures etc are handled in `tests/backend/conftest.py`, `tests/frontend/conftest.py`, `pytest.ini`, and `tests/fixtures_for_tests.py`
- Environment variables are validated using `env_config.getenv()`

## In CI

The "Backend tests" job in `.github/workflows/lint-and-typecheck.yml` runs the whole suite on every
pull request, on plain Postgres 15 with no Supabase and no real keys. It also shows the smallest
`.env.testing` that works. It installs `requirements-test.txt`.

## One run at a time

All sessions on a machine share one `hellozenno_test` database. At the start of a run,
`tests/backend/conftest.py` drops and recreates every table, and it empties them all around each
test. So two runs at once break each other: the failure count changes from run to run, with errors
such as `relation "userlemma" does not exist` and foreign key violations, though nothing is wrong
with the code.

- Before trusting a result, check that nobody else is running the suite: `ps aux | grep pytest`.
- There is nothing to repair afterwards. The next run on its own rebuilds the tables.
- Don't reach for `./scripts/local/migrate.sh`. Each run builds the test tables by
  running every migration itself, and that script migrates the **dev** database named in
  `.env.local`. `test_migrations.py` also creates and drops databases of its own, so the user in `.env.testing` needs the `CREATEDB` privilege.
- To compare before and after while others are working, use a separate git worktree with its own
  test database (its name must end in `_test`).

## Test Utilities

Common test utilities are available in `tests/backend/utils_for_testing.py`:

- `assert_html_response(response, status_code=200)`: Assert that a response is a valid HTML response with the expected status code
- `extract_data_attribute(html, attribute_name)`: Extract a data attribute value from HTML
- `get_sourcedir_and_file(client, target_language_code="el")`: Get a sourcedir and sourcefile for testing
- `with_wordform_search_mock(func)`: Decorator to patch the quick_search_for_wordform function

## Test Fixtures

Test fixtures are defined in `tests/fixtures_for_tests.py` and `tests/backend/conftest.py`. The main fixtures are:

- `fixture_for_testing_db`: Create a test database connection
- `clean_tables`: Clean all tables between tests using TRUNCATE
- `test_data`: Create test data in the database
- `client`: Create a test client with database connection

## Database Testing Best Practices

- The test database fixture in conftest.py automatically binds all models
- Only use `test_db.bind_ctx([Model1, Model2, ...])` when working with multiple related models together in a test
- For single model operations, the binding is already handled by the test database fixture
- Tables are automatically cleaned between tests using TRUNCATE

## Test Mocks

Test mocks are organized in the `tests/mocks/` directory:
- `audio_mocks.py`: Mocks for audio-related functionality (ElevenLabs, Whisper)
- `gpt_mocks.py`: Mocks for GPT and LLM functionality
- `youtube_mocks.py`: Mocks for YouTube download functionality
- `search_mocks.py`: Mocks for search functionality

Common mocks are exported through `tests/mocks/__init__.py` for easy importing:
```python
from tests.mocks import mock_quick_search_for_wordform, mock_openai_whisper
```

Test-specific mocks should remain in their respective test files.

## Running Tests

- Run tests with `pytest` (no need to set PYTHONPATH - it's configured in pytest.ini)
- Prefer Pytest's `-x` and `--lf` flags often to focus on just the tests that need work
- Use `-v` for verbose output showing individual test names
- Use `-k pattern` to run tests matching a pattern

## Best Practices

1. Use the `assert_html_response` function to check response status codes and content types
2. Use the specific `create_test_*` functions from `tests/fixtures_for_tests.py` to create test entities with default values
3. Use the `with_wordform_search_mock` decorator to mock the wordform search function
4. Keep tests focused on a single piece of functionality
5. Use descriptive test names that indicate what is being tested
6. Use the `test_data` fixture for common test data
7. Clean up after tests using the `clean_tables` fixture
8. Use mocks for external services and slow operations

## Integration-first strategy and common failure modes (backend)

Prioritize end-to-end view/API tests over unit tests. Keep a small, representative set of high-value integration tests; avoid duplicative unit tests that re-check ORM details or template internals.

When writing or fixing backend tests, watch for these common issues:

1) Missing blueprint registration in the test app (High impact)
   - Symptom: Jinja `url_for('languages_views.languages_list_vw')` BuildError in templates like `base.jinja`.
   - Fix: Ensure `languages_views_bp` is registered in the test client app (in `tests/backend/conftest.py`).
     ```python
     from views.languages_views import languages_views_bp
     app.register_blueprint(languages_views_bp)
     ```

2) Auth-protected API endpoints returning 401 in tests (High impact)
   - Many `/api/*` routes use `@api_auth_required`. In tests, either attach an Authorization header with a valid test token, or temporarily bypass auth.
   - Simple bypass for the suite (recommended for integration tests that don't care about auth itself):
     ```python
     # in tests/backend/conftest.py
     import pytest
     @pytest.fixture(autouse=True)
     def bypass_api_auth(monkeypatch):
         from utils import auth_utils
         def fake_attempt():
             from flask import g
             g.user = {"id": "00000000-0000-0000-0000-000000000000", "email": "test@example.com"}
             g.user_id = g.user["id"]
             g.profile = None
             return True
         monkeypatch.setattr(auth_utils, "_attempt_authentication_and_set_g", fake_attempt)
     ```

   - The suite does this for every test, and also sets `g.user` before each request. So **no test
     exercises the logged-out path** unless it registers a later `before_request` that clears
     `g.user`.

3) External services called during tests (Medium impact)
   - Never call ElevenLabs/Whisper/YouTube in tests. Use mocks from `tests/mocks/`.
   - A test that tries to reach another server fails with "Tried to reach ...", even if our code
     catches the error: see `tests/network_guard.py`. Mark a check that is run on purpose, and
     skipped otherwise, with `@pytest.mark.uses_network`.
   - ElevenLabs is already faked for every test, by the `elevenlabs` fixture in `conftest.py`. It
     replaces their server, not their SDK or our code, so a test fails if we call the SDK wrongly.
     Take the fixture as an argument to see what was requested, or to make it fail.

4) Language segmentation resources (Low impact)
   - Chinese/Japanese ICU dictionaries may be unavailable in CI. Related tests skip when dictionaries are missing; that’s expected.

Guidance: keep a lean suite focused on page/API flows and critical behaviors; remove or consolidate low-signal unit tests that duplicate coverage or require heavy mocking.


