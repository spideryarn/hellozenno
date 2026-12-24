from datetime import datetime
import logging
import json
from flask import (
    Blueprint,
    jsonify,
    request,
    render_template,
)

from utils.db_connection import get_db
from utils.error_utils import safe_error_message

# Create blueprint for system views with the /sys prefix
system_views_bp = Blueprint("system_views", __name__, url_prefix="/sys")

# Configure logging
logger = logging.getLogger(__name__)


@system_views_bp.route("/health-check")
def health_check_vw():
    """Health check endpoint that verifies app and database functionality."""
    try:
        # Get database metrics
        db = get_db()
        db_metrics = get_db_metrics(db)

        # Get application metrics
        app_metrics = {
            "timestamp": datetime.now().isoformat(),
        }

        # Determine overall status based on database connectivity
        is_healthy = db_metrics["connected"]

        response = {
            "status": "healthy" if is_healthy else "unhealthy",
            "database": db_metrics,
            "application": app_metrics,
        }

        # Log metrics for monitoring
        logger.info("Health check metrics: %s", response)

        return jsonify(response), 200 if is_healthy else 500

    except Exception as e:
        return (
            jsonify(
                {
                    "status": "unhealthy",
                    "error": safe_error_message(e, "health check"),
                    "timestamp": datetime.now().isoformat(),
                }
            ),
            500,
        )


def get_db_metrics(db):
    """Get database metrics.

    Args:
        db: Database connection

    Returns:
        dict: Database metrics
    """
    try:
        # Test database connection with a simple query
        cursor = db.execute_sql("SELECT 1")
        cursor.fetchone()
        cursor.close()

        return {"connected": True}
    except Exception as e:
        return {
            "connected": False,
            "error": safe_error_message(e, "database connection test"),
        }


# Route test page for URL registry
@system_views_bp.route("/route-test")
def route_test_vw():
    """Test page for URL registry and route resolution."""
    return render_template("route_test.jinja")
