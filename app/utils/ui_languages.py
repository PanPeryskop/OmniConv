UI_LANGUAGES = {'en': 'English', 'pl': 'Polski', 'de': 'Deutsch'}


def init_languages(app):
    app.jinja_env.globals['ui_languages'] = UI_LANGUAGES
