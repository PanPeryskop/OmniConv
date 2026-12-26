import json
import os

from ...utils.client import LOCAL_OWNER
from ...utils.exceptions import CodedError
from ...utils.protect import seal, unseal
from .. import anki_source
from ..forms import fill, match
from ..forms import review as form_review
from ..forms import sources as form_sources
from ..forms.fields import from_dict
from ..forms.profile import profiles
from ..llm import LLMService
from .core import Step, register, switch, text

ACCEPTED = tuple(dict.fromkeys(('pdf', fill.WORD, *fill.IMAGE_FORMATS, *form_sources.SHEET_KINDS, *anki_source.SUPPORTED_FORMATS)))


def model_status():
    return LLMService().chosen_status(LLMService.anki_model, max_age=2)


class Kept:
    def __init__(self, units):
        self.units = units

    def find(self, scope, key):
        known = self.units.find(scope, key) if self.units else None
        try:
            return json.loads(unseal(known)) if known else None
        except (OSError, ValueError):
            return None

    def keep(self, scope, key, value, total=None):
        if self.units:
            self.units.enter(scope, total)
            self.units.keep(scope, key, seal(json.dumps(value)))

    def file(self, name, path, context):
        return self.units.copies(name, [path])[0] if self.units and path.startswith(context.folder) else path


def read_form(item, context, kept):
    known = kept.find('reading', 'form')
    if not known or not os.path.isfile(known['path']):
        form = fill.read_form(item.path, item.name, context)
        form.path = kept.file('form', form.path, context)
        known = {**vars(form), 'fields': [field.as_dict() for field in form.fields]}
        kept.keep('reading', 'form', known)
    return fill.Form(**{**known, 'fields': [from_dict(field) for field in known['fields']], 'notes': [*known['notes']]})


def read_source(number, item, context, kept):
    key = f'source{number}'
    known = kept.find('reading', key)
    if not known or not os.path.isfile(known['path']):
        known = form_sources.read_source({'id': key, 'path': item.path, 'name': item.name}, context)
        known['path'] = kept.file(key, known['path'], context)
        kept.keep('reading', key, known)
    return known


def read_sources(items, context, form, kept):
    found, unread, hidden = [], 0, 0
    for number, item in enumerate(items):
        context.check()
        with context.part(0.3 + 0.2 * number / len(items), 0.2 / len(items)):
            try:
                source = read_source(number, item, context, kept)
            except CodedError as error:
                if error.code == 'err_cancelled':
                    raise
                unread += 1
                continue
        hidden += source['hidden']
        found.append(source)
    form.note('note_form_unread', unread)
    form.note('note_form_hidden', hidden)
    return found


def answers_from(sources, form, context, kept):
    numbers = match.Numbers(sources)
    ruled = {field.id: match.rule_find(field, numbers) for field in form.fields}
    if model_status()[0] != 'ok':
        form.note('note_form_no_model')
        return {}, ruled
    reader = context.hold(match.FormReader())
    found, state = reader.match(form.fields, sources, numbers, lambda share: context.report(0.5 + 0.45 * share), kept)
    if state['problem']:
        form.note('note_form_no_model')
    else:
        form.note('note_form_lost', state['lost'])
    form.note('note_form_cut', state['cut'])
    return found, ruled


def fill_form(items, options, context):
    chosen = options['profile']
    if chosen and context.owner != LOCAL_OWNER:
        raise CodedError('err_access_local_only', 'Saved details work only on the computer running OmniConv')
    people = profiles.load() if chosen else []
    if chosen and not any(person['id'] == chosen for person in people):
        raise CodedError('err_form_details_gone', 'These details no longer exist')
    kept = Kept(context.units)
    with fill.quiet_failures():
        context.report(0, 'forms_reading')
        with context.part(0, 0.3):
            form = read_form(items[0], context, kept)
        sources = read_sources(items[1:], context, form, kept)
        context.report(0.5, 'forms_filling')
        found, ruled = answers_from(sources, form, context, kept) if sources else ({}, {})
        finds = {field.id: fill.combined(fill.from_profile(field, people, chosen), found.get(field.id), ruled.get(field.id, [])) for field in form.fields}
        context.check()
        form_review.keep(context.owner, form, finds, sources, options['flat'], context.language, context.job_id)
    return []


register(Step('fill_form', 'file', ACCEPTED, fill_form, '', {'profile': text(), 'flat': switch()}, together=True, aside=True, hidden=True, gives=lambda _extension, _options: fill.FORM))
