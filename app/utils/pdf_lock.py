import functools
import inspect
import os
import threading
import traceback

pdf_lock = threading.RLock()
before_open = {'ask': None}
GUARDED = (
    'Annot', 'Archive', 'DisplayList', 'Document', 'DocumentWriter', 'Font', 'Link', 'Outline', 'Page', 'Pixmap',
    'Shape', 'Story', 'TextPage', 'TextWriter', 'TOOLS', 'Widget',
)


def one_at_a_time(work, lock=pdf_lock):
    @functools.wraps(work)
    def guarded(*args, **kwargs):
        with lock:
            return work(*args, **kwargs)
    guarded.guarded = True
    return guarded


def guarded_member(member):
    if isinstance(member, staticmethod):
        return staticmethod(one_at_a_time(member.__func__))
    if isinstance(member, property):
        return property(*(accessor and one_at_a_time(accessor) for accessor in (member.fget, member.fset, member.fdel)), member.__doc__)
    if inspect.isfunction(member) and not inspect.isgeneratorfunction(member) and not hasattr(member, 'guarded'):
        return one_at_a_time(member)
    return None


def release_after_failure(work):
    @functools.wraps(work)
    def opened(*args, **kwargs):
        try:
            return work(*args, **kwargs)
        except Exception as error:
            failure = error
            while failure:
                traceback.clear_frames(failure.__traceback__)
                failure = failure.__cause__
            raise
    return opened


def asked_first(work):
    @functools.wraps(work)
    def opened(self, filename=None, *args, **kwargs):
        if before_open['ask'] and isinstance(filename, (str, os.PathLike)) and not args and not kwargs.get('stream'):
            before_open['ask'](os.fspath(filename))
        return work(self, filename, *args, **kwargs)
    opened.guarded = True
    return opened


def install():
    import pymupdf
    if hasattr(pymupdf, 'omniconv_lock'):
        return
    pymupdf.Document.__init__ = release_after_failure(pymupdf.Document.__init__)
    for name in GUARDED:
        owner = getattr(pymupdf, name)
        for key, member in list(vars(owner).items()):
            replacement = guarded_member(member)
            if replacement is not None:
                setattr(owner, key, replacement)
    pymupdf.Document.__init__ = asked_first(pymupdf.Document.__init__)
    pymupdf.omniconv_lock = pdf_lock
