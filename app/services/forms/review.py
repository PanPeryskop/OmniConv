import os

from ...utils.exceptions import CodedError
from .. import reviews
from . import fill
from .fields import from_dict

ENDINGS = {'en': 'filled', 'pl': 'wypelniony', 'de': 'ausgefuellt', 'es': 'rellenado'}


def keep(owner, form, finds, sources, flat, language, job_id):
    items = fill.items_of(form, finds)
    used = {item['place']['file'] for item in items if item['place']}
    files = {fill.FORM: (form.path, form.name), **{source['id']: (source['path'], source['name']) for source in sources if source['id'] in used}}
    data = {'fields': [field.as_dict() for field in form.fields], 'kind': form.kind, 'flat': flat}
    return reviews.reviews.create(owner, fill.FORM, form.name, items, files, data, form.notes, language, job_id)


def apply(review, folder):
    with fill.quiet_failures():
        fields, kind = [from_dict(field) for field in review.data['fields']], review.data['kind']
        values = fill.answers(review)
        if not any(values.values()):
            raise CodedError('err_form_nothing', 'Approve at least one answer')
        name = f'{os.path.splitext(review.files[fill.FORM]["name"])[0]}_{ENDINGS.get(review.language, ENDINGS["en"])}.{kind}'
        path = os.path.join(folder, f'form.{kind}')
        if kind == fill.WORD:
            fill.write_word(review.files[fill.FORM]['path'], path, fields, values)
        else:
            fill.write_pdf(review.files[fill.FORM]['path'], path, fields, values, review.data['flat'])
        return path, name


reviews.register(fill.FORM, apply, private=True)
