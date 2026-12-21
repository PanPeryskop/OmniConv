import functools
import inspect
import threading

pdf_lock = threading.RLock()
GUARDED = (
    'Annot', 'Archive', 'DisplayList', 'Document', 'DocumentWriter', 'Font', 'Link', 'Outline', 'Page', 'Pixmap',
    'Shape', 'Story', 'TextPage', 'TextWriter', 'TOOLS', 'Widget',
)


def one_at_a_time(work):
    @functools.wraps(work)
    def guarded(*args, **kwargs):
        with pdf_lock:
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


def install():
    import pymupdf
    if hasattr(pymupdf, 'omniconv_lock'):
        return
    for name in GUARDED:
        owner = getattr(pymupdf, name)
        for key, member in list(vars(owner).items()):
            replacement = guarded_member(member)
            if replacement is not None:
                setattr(owner, key, replacement)
    pymupdf.omniconv_lock = pdf_lock
