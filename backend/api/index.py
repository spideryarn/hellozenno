"""Main Flask application."""

import os
import sys

# Add the parent directory to sys.path to allow importing from the root directory
# This must be done before any imports from modules within the project
my_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(my_path)
print(my_path)
# sys.exit(0)

from loguru import logger
from flask import Flask, request, jsonify
from flask_cors import CORS

from utils.env_config import is_vercel, FLASK_SECRET_KEY, VITE_FRONTEND_URL
from utils.logging_utils import setup_logging
from utils.url_utils import decode_url_params
from utils.error_utils import (
    register_pool_exhaustion_handler,
    register_server_error_handler,
)
from utils.url_registry import generate_typescript_routes
from utils.language_data_generator import generate_typescript_language_data

# Configure logging with loguru
setup_logging(log_to_file=True, max_lines=200)


def create_app():
    """Create and configure the Flask application."""
    logger.info("Creating Flask application")

    # The pages are all in the SvelteKit frontend: there are no templates or static files here
    app = Flask(__name__, static_folder=None)

    # Enable CORS for API endpoints.
    #
    # 5173 is Vite's default, but it is not always ours: on Greg's shared remote box
    # another repo's dev server usually holds it, so the frontend runs on whatever
    # port is free. VITE_FRONTEND_URL already records which one that is (the frontend
    # reads it too), so allow it rather than hardcoding a port the dev server may not
    # be on -- otherwise every browser->API call fails preflight, and the only symptom
    # is a CORS message in the console.
    dev_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        VITE_FRONTEND_URL,
    ]
    allowed_origins = list(dict.fromkeys(dev_origins + ["https://www.hellozenno.com"]))

    CORS(
        app,
        supports_credentials=True,
        origins=allowed_origins,
        resources={
            r"/api/*": {"origins": allowed_origins},
            r"/language/*": {
                "origins": allowed_origins
            },  # Ensure /language routes are covered
            # r"/lang/*/flashcards/*": {
            #     "origins": "*"
            # },  # Allow all origins for flashcard endpoints with new URL structure
            # r"/api/lang/*": {
            #     "origins": "*"
            # },  # Allow all origins for language-related API endpoints
        },
    )

    app.config["SECRET_KEY"] = FLASK_SECRET_KEY

    # Set production flag based on environment
    app.config["IS_PRODUCTION"] = is_vercel()

    # Initialize database
    from utils.db_connection import init_db

    init_db(app)

    # Register blueprints
    from views.system_views import system_views_bp
    from views.auth_api import auth_api_bp
    from views.sourcefile_views import sourcefile_views_bp

    # Register system views first to ensure essential routes are matched first
    app.register_blueprint(system_views_bp)

    # Register system management blueprints
    app.register_blueprint(auth_api_bp)

    # Register remaining blueprints
    app.register_blueprint(sourcefile_views_bp)

    # Register the new API blueprints
    from views.sourcedir_api import sourcedir_api_bp
    from views.wordform_api import wordform_api_bp
    from views.lemma_api import lemma_api_bp
    from views.phrase_api import phrase_api_bp
    from views.sourcefile_api import sourcefile_api_bp
    from views.sourcefile_api_processing import sourcefile_processing_api_bp
    from views.sentence_api import sentence_api_bp
    from views.languages_api import languages_api_bp
    from views.flashcard_api import flashcard_api_bp
    from views.search_api import search_api_bp
    from views.learn_api import learn_api_bp
    from views.profile_api import profile_api_bp
    from views.admin_api import admin_api_bp

    app.register_blueprint(sourcedir_api_bp)
    app.register_blueprint(wordform_api_bp)
    app.register_blueprint(lemma_api_bp)
    app.register_blueprint(phrase_api_bp)
    app.register_blueprint(sourcefile_api_bp)
    app.register_blueprint(sourcefile_processing_api_bp)
    app.register_blueprint(sentence_api_bp)
    app.register_blueprint(languages_api_bp)
    app.register_blueprint(flashcard_api_bp)
    app.register_blueprint(search_api_bp)
    app.register_blueprint(learn_api_bp)
    app.register_blueprint(profile_api_bp)
    app.register_blueprint(admin_api_bp)

    # Add middleware to handle URL decoding for all routes - see docs/planning/250316_vercel_url_encoding_fix.md
    app.before_request(decode_url_params)

    with app.app_context():
        # In development mode, generate TypeScript routes and language data files
        if not app.config["IS_PRODUCTION"]:
            # Generate routes
            ts_output_path = generate_typescript_routes(app)
            logger.info(f"Generated TypeScript routes at {ts_output_path}")

            # Generate language data
            lang_output_path = generate_typescript_language_data(app)
            logger.info(f"Generated TypeScript language data at {lang_output_path}")

    # Register error handlers
    register_pool_exhaustion_handler(app)
    register_server_error_handler(app)

    @app.errorhandler(404)
    def page_not_found(e):
        # Check if this is an API request
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "error": "Not found",
                        "status_code": 404,
                        "endpoint": request.endpoint,
                        "url": request.url,
                    }
                ),
                404,
            )
        return "Not found", 404, {"Content-Type": "text/plain; charset=utf-8"}

    # Added CLI commands for TypeScript file generation
    @app.cli.command("generate-routes-ts")
    def generate_routes_ts_command():
        """Generate TypeScript route definitions from Flask app.url_map."""
        with app.app_context():
            ts_output_path = generate_typescript_routes(app)
        logger.info(f"Generated TypeScript routes at {ts_output_path}")

    @app.cli.command("generate-language-data")
    def generate_language_data_command():
        """Generate TypeScript language data from application config."""
        with app.app_context():
            lang_output_path = generate_typescript_language_data(app)
        logger.info(f"Generated TypeScript language data at {lang_output_path}")

    @app.cli.command("generate-all-ts")
    def generate_all_ts_command():
        """Generate all TypeScript files (routes and language data)."""
        with app.app_context():
            ts_output_path = generate_typescript_routes(app)
            lang_output_path = generate_typescript_language_data(app)
        logger.info(f"Generated TypeScript routes at {ts_output_path}")
        logger.info(f"Generated TypeScript language data at {lang_output_path}")

    logger.info("Application initialized successfully")
    return app


# Create the Flask application instance
app = create_app()


# This is important for Vercel deployment
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
