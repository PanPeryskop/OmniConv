UI_LANGUAGES = {'en': 'English', 'pl': 'Polski', 'de': 'Deutsch', 'es': 'Español'}


def init_languages(app):
    app.jinja_env.globals['ui_languages'] = UI_LANGUAGES
