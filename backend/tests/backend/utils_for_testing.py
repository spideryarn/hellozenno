"""Common utilities for backend tests."""

from urllib.parse import urlencode

from flask import url_for

from utils.url_registry import endpoint_for


def build_url_with_query(client, view_func, query_params=None, **url_params):
    """
    Build a complete URL with route and query parameters for testing.

    This helper makes it easier to build URLs for testing views by handling both
    route parameters and query parameters.

    Args:
        client: The Flask test client
        view_func: The view function
        query_params: Optional dict of query parameters
        **url_params: Route parameters as keyword arguments
    """
    # Using client.application.test_request_context for Flask context
    with client.application.test_request_context():
        # Get the correct endpoint string using our helper
        endpoint_string = endpoint_for(view_func)
        base_url = url_for(endpoint_string, **url_params)

    if query_params:
        query_string = urlencode(query_params)
        return f"{base_url}?{query_string}"

    return base_url
