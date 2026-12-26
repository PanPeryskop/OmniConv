from ..anki_source import IMAGE_FORMATS, SUPPORTED_FORMATS
from .core import Step, register, switch, text

ACCEPTED = tuple(dict.fromkeys(('pdf', 'docx', *IMAGE_FORMATS, 'xlsx', 'csv', *SUPPORTED_FORMATS)))


def fill_form(items, options, context):
    from ..forms.run import fill_form as fill
    return fill(items, options, context)


register(Step('fill_form', 'file', ACCEPTED, fill_form, '', {'profile': text(), 'flat': switch()}, together=True, aside=True, hidden=True, gives=lambda _extension, _options: 'form'))
