"""The route names that the frontend uses, and what the backend does with other addresses."""

import re
from pathlib import Path

import pytest

from utils.url_registry import endpoint_for, generate_route_registry
from views.sourcedir_api import create_sourcedir_api

ROUTES_TS = Path(__file__).resolve().parents[3] / "frontend/src/lib/generated/routes.ts"


def test_endpoint_for():
    assert endpoint_for(create_sourcedir_api) == "sourcedir_api.create_sourcedir_api"


def test_typescript_routes_match_flask_routes(real_app):
    """If this fails, run `flask generate-routes-ts`: see backend/docs/URL_REGISTRY.md."""
    typescript_routes = dict(re.findall(r'(\w+): "([^"]+)"', ROUTES_TS.read_text()))

    assert typescript_routes == generate_route_registry(real_app)


@pytest.mark.parametrize("path", ["/", "/languages", "/language/el/wordform/γάτα"])
def test_pages_are_not_found_here_as_they_are_in_the_frontend(real_app, path):
    response = real_app.test_client().get(path)

    assert (response.status_code, response.mimetype) == (404, "text/plain")
    assert path not in response.get_data(as_text=True)


def test_unknown_api_address_is_a_404_in_json(real_app):
    response = real_app.test_client().get("/api/nothing-here")

    assert response.status_code == 404
    assert response.get_json()["error"] == "Not found"
