import secrets

from flask import g, request

INLINE_STYLE_PAGES = ('/anki', '/chat', '/api/docs')

POLICY = {
    'default-src': "'self'",
    'script-src': "'self' 'nonce-{nonce}'",
    'style-src': "'self' 'unsafe-inline'",
    'style-src-elem': "'self' {styles}",
    'style-src-attr': "'unsafe-inline'",
    'img-src': "'self' data: blob:",
    'media-src': "'self' blob:",
    'font-src': "'self' data:",
    'connect-src': "'self' ws: wss:",
    'worker-src': "'self' blob:",
    'object-src': "'none'",
    'base-uri': "'self'",
    'form-action': "'self'",
    'frame-ancestors': "'none'",
}


def script_nonce():
    if 'script_nonce' not in g:
        g.script_nonce = secrets.token_urlsafe(16)
    return g.script_nonce


def add_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    if response.mimetype in ('text/html', 'image/svg+xml'):
        policy = '; '.join(f'{name} {value}' for name, value in POLICY.items())
        response.headers.setdefault('Content-Security-Policy', policy.format(nonce=script_nonce(), styles="'unsafe-inline'" if request.path in INLINE_STYLE_PAGES else f"'nonce-{script_nonce()}'"))
    return response


def init_security(app):
    app.after_request(add_headers)
    app.add_template_global(script_nonce)
