"""The admin's list of users."""

from datetime import datetime

import pytest
from flask import Flask, g

from db_models import AuthUser, Profile
from utils import auth_utils
from utils.error_utils import register_server_error_handler
from views import admin_api

USER_IDS = [f"33333333-3333-3333-3333-33333333333{n}" for n in range(5)]


@pytest.fixture
def get_users(fixture_for_testing_db, monkeypatch):
    """Ask for the list as an admin, and get the response."""
    db = fixture_for_testing_db

    def sign_in():
        g.user, g.profile, g.is_admin = {"id": "an-admin"}, Profile(), True
        return True

    monkeypatch.setattr(auth_utils, "_attempt_authentication_and_set_g", sign_in)
    app = Flask(__name__)
    app.register_blueprint(admin_api.admin_api_bp)
    register_server_error_handler(app)
    # Whether the tests' own user is listed doesn't matter, but how many are does
    others = list(AuthUser.select().dicts())
    AuthUser.delete().execute()
    # Written in reverse, or a list in no particular order would look right
    for user_id in reversed(USER_IDS):
        AuthUser.insert(id=user_id, created_at=datetime(2026, 1, 1)).execute()
    yield lambda **query: app.test_client().get("/api/admin/users", query_string=query)
    if db.is_closed():
        db.connect()
    AuthUser.delete().execute()
    AuthUser.insert_many(others).execute()


def ids(response):
    assert response.status_code == 200
    assert response.get_json()["total"] == len(USER_IDS)
    return [row["id"] for row in response.get_json()["rows"]]


@pytest.mark.parametrize("sort", [{}, {"sortField": "email"}])
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_user_is_on_one_page_of_the_list(get_users, sort, direction):
    pages = [
        ids(get_users(page=page, page_size=2, sortDir=direction, **sort))
        for page in (1, 2, 3)
    ]
    assert pages == [USER_IDS[:2], USER_IDS[2:4], USER_IDS[4:]]


def test_users_can_be_sorted_by_language(get_users):
    languages = ["fr", "el", "it", "de", "es"]
    for user_id, code in zip(USER_IDS, languages):
        Profile.create(user_id=user_id, target_language_code=code)
    for direction in ("asc", "desc"):
        response = get_users(sortField="target_language_code", sortDir=direction)
        ids(response)
        listed = [row["target_language_code"] for row in response.get_json()["rows"]]
        assert listed == sorted(languages, reverse=direction == "desc")


def test_users_with_different_dates_are_listed_by_date(get_users):
    for user_id, day in zip(USER_IDS, (3, 5, 1, 4, 2)):
        AuthUser.update(created_at=datetime(2026, 1, day)).where(
            AuthUser.id == user_id
        ).execute()
    oldest_first = [USER_IDS[n] for n in (2, 4, 0, 3, 1)]
    assert ids(get_users(sortField="created_at", sortDir="asc")) == oldest_first
    assert ids(get_users()) == oldest_first[::-1]


@pytest.mark.parametrize("query", ["COUNT(", "LIMIT"])
def test_a_list_that_cannot_be_read_is_an_error(get_users, monkeypatch, query):
    database = AuthUser._meta.database
    execute_sql = database.execute_sql

    def fail(sql, *args, **kwargs):
        if query in sql and '"users"' in sql:
            raise RuntimeError("the database went away")
        return execute_sql(sql, *args, **kwargs)

    monkeypatch.setattr(database, "execute_sql", fail)
    response = get_users()
    assert response.status_code == 500
    assert "went away" not in response.get_data(as_text=True)
