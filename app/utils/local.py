import functools

from flask import jsonify, request


def is_local_request():
    return bool(request.environ.get('omniconv.local'))


def local_only(view):
    @functools.wraps(view)
    def guarded(*args, **kwargs):
        if is_local_request():
            return view(*args, **kwargs)
        error = {'type': 'AccessError', 'code': 'err_access_local_only', 'message': 'This works only on the computer running OmniConv, at the localhost address'}
        return jsonify({'success': False, 'data': None, 'error': error}), 403
    return guarded
