import logging
import os
import shutil
from flask import Flask
from flask_cors import CORS

from .config import Config

logger = logging.getLogger(__name__)


def cleanup_folder(folder_path):
    if os.path.exists(folder_path):
        for filename in os.listdir(folder_path):
            file_path = os.path.join(folder_path, filename)
            try:
                if os.path.isfile(file_path):
                    os.unlink(file_path)
                elif os.path.isdir(file_path):
                    shutil.rmtree(file_path)
            except OSError:
                logger.warning('Could not remove %s', file_path)


def create_app(config_class=Config):
    from .utils import pdf_lock
    pdf_lock.install()

    app = Flask(__name__)
    app.config.from_object(config_class)

    CORS(app, origins=[r'^moz-extension://[0-9a-f-]+$', r'^chrome-extension://[a-p]{32}$'], supports_credentials=True)

    from .routes.websocket import init_socketio
    socketio = init_socketio(app)
    app.socketio = socketio

    from .utils.security import init_security
    init_security(app)
    from .utils.disk import init_disk_guard
    init_disk_guard(app)
    from .utils.ui_languages import init_languages
    init_languages(app)

    from .utils.assets import init_assets
    init_assets(app)

    from .services.settings import settings
    settings.init_app(app)

    from .utils.network import AccessGuard
    app.wsgi_app = AccessGuard(app.wsgi_app)

    cleanup_folder(app.config['UPLOAD_FOLDER'])

    from .services.pdf_guard import pdf_guard
    pdf_guard.init_app(app)
    pdf_lock.before_open['ask'] = pdf_guard.ensure

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    os.makedirs(app.config['OUTPUT_FOLDER'], exist_ok=True)

    from .services.anki_decks import decks
    from .services.database import database
    from .services.job_registry import registry
    from .services.library import library
    database.init_app(app)
    registry.init_app(app)
    decks.init_app(app)
    library.init_app(app)
    from .services.reviews import reviews
    reviews.init_app(app)
    from .services.translation.memory import glossaries, translation_memory
    glossaries.init_app(app)
    translation_memory.init_app(app)
    from .services.forms.profile import profiles
    profiles.init_app(app)
    from .services.invoices.accounts import accounts
    accounts.init_app(app)

    from .services.speech import speech_models
    speech_models.init_app(app)

    from .services.sound_models import SOUND_PACKS
    for pack in SOUND_PACKS.values():
        pack.init_app(app)

    from .services.ocr.models import page_models
    page_models.init_app(app)

    from .services.live_lecture import live_lectures
    from .services.recipes import recipes
    live_lectures.init_app(app)
    from .services.step_jobs import step_jobs
    recipes.init_app(app)
    step_jobs.init_app(app)
    from .services import windows_menu
    from .services.watched import watched_folders
    watched_folders.init_app(app)
    windows_menu.refresh()

    from .services.doc_index import document_index
    from .services.search_models import search_models
    search_models.init_app(app)
    document_index.init_app(app)
    from .services.finder import finder
    finder.init_app(app)
    from .services.library_search import library_search
    library_search.init_app(app)
    from .services.gathering.drafts import drafts
    drafts.init_app(app)
    decks.on_removed = library.on_removed = library.forget_answers

    from .utils.client import init_client_id
    init_client_id(app)

    from .services.font_match import FontLibrary
    FontLibrary.shared().warm()

    from .services.scheduler import start_cleanup_scheduler, run_cleanup
    run_cleanup(app)
    start_cleanup_scheduler(app)

    from .routes.views import views_bp
    from .routes.api import api_bp

    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp, url_prefix='/api')

    from .routes.swagger import swagger_bp
    app.register_blueprint(swagger_bp, url_prefix='/api')

    from .routes.system import system_bp
    app.register_blueprint(system_bp)

    from .routes.youtube import youtube_bp
    app.register_blueprint(youtube_bp)

    from .routes.sharepoint import expire_cookies, sharepoint_bp
    app.register_blueprint(sharepoint_bp)
    expire_cookies(app)

    from .utils.cookies import clear_cookie_copies
    clear_cookie_copies(app)

    from .utils.exceptions import register_error_handlers
    register_error_handlers(app)

    return app
