import contextlib
import logging
import os
import shutil
import traceback
from dataclasses import dataclass, field

from ...utils.exceptions import CodedError, shortage_code
from .. import office
from ..anki_source import IMAGE_FORMATS
from ..steps.core import StepsStopped
from . import pdf, scans, word
from .checks import UNIQUE, fits, same
from .fields import ON, OWN
from .meaning import ACCOUNT, CONSENT, SIGNATURE
from .profile import all_details
from .values import shown

logger = logging.getLogger(__name__)

FORM = 'form'
PROFILE = 'profile'
WORD = 'docx'
MAX_CHOICES = 8
WEAK = ('no_proof', 'wrong_number', 'many_numbers', 'rule')


@dataclass
class Find:
    value: str
    source: str
    sure: bool = False
    reason: str = 'no_proof'
    quote: str = ''
    place: dict = None
    key: str = ''


@dataclass
class Form:
    path: str
    name: str
    kind: str
    fields: list
    capitals: bool = False
    sizes: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def note(self, code, count=1):
        if count:
            self.notes.append({'code': code, 'count': count})


@contextlib.contextmanager
def quiet_failures():
    try:
        yield
    except (CodedError, StepsStopped):
        raise
    except Exception as error:
        frames = traceback.extract_tb(error.__traceback__)[-6:]
        logger.error('A form could not be processed: %s at %s', type(error).__name__, ' < '.join(f'{os.path.basename(frame.filename)}:{frame.lineno}' for frame in reversed(frames)))
        raise CodedError(shortage_code(error) or 'err_form_failed', 'The form could not be processed') from None


def read_pdf_form(path, name, context):
    target, picture = context.target('form.pdf'), is_picture(name)
    with pdf.pymupdf.open() if picture else pdf.open_form(path) as doc:
        scanned = [0] if picture else pdf.scanned_pages(doc)
        sheets = scans.read_scans(doc, scanned, context, path if picture else None) if scanned else {}
        fields, capitals = pdf.read_fields(doc, context.check, sheets)
        if not fields:
            raise CodedError('err_form_no_fields', 'No fields were found in this file')
        doc.save(target, garbage=1, encryption=pdf.pymupdf.PDF_ENCRYPT_NONE)
        sizes = [[page.rect.width, page.rect.height] for page in doc]
    return Form(target, name, 'pdf', fields, capitals, sizes)


def read_word_form(path, name, context):
    try:
        office.check_package(path)
    except office.OfficeError as error:
        raise CodedError(error.code, 'This form cannot be read') from None
    document = word.open_word(path)
    context.check()
    fields, capitals = word.read_fields(document)
    if not fields:
        raise CodedError('err_form_no_fields', 'No fields were found in this file')
    target = context.target('form.docx')
    shutil.copyfile(path, target)
    return Form(target, name, WORD, fields, capitals)


def read_form(path, name, context):
    return (read_word_form if name.lower().endswith('.docx') else read_pdf_form)(path, name, context)


def is_picture(name):
    return os.path.splitext(name)[1].lstrip('.').lower() in IMAGE_FORMATS


def person_for(field, people, chosen):
    if field.person == OWN:
        return next((person for person in people if person['id'] == chosen), None)
    if field.person == 'spouse':
        found = [person for person in people if person['relation'] == 'spouse' and person['id'] != chosen]
        return found[0] if len(found) == 1 else None
    return None


def from_profile(field, people, chosen):
    person = person_for(field, people, chosen) if field.kind == 'text' and field.keys and field.guard != SIGNATURE else None
    if not person:
        return []
    details = all_details(person)
    found = [(key, shown(field, key, details[key])) for key in field.keys if key in details]
    if not found or not field.either and len(found) < len(field.keys):
        return []
    own = field.person == OWN
    if field.either:
        found.sort(key=lambda pair: pair[0] != ('nip' if person['relation'] == 'company' else 'pesel'))
        single = len(found) == 1 and not any(key in UNIQUE for key in field.keys)
        return [Find(value, PROFILE, own and single, '' if own and single else 'either', key=key) for key, value in found]
    value = ', '.join(value for _key, value in found)
    alone = len(found) == 1
    return [Find(value, PROFILE, own and alone, '' if own and alone else 'person' if not own else 'joined', key=found[0][0] if alone else '')]


def distinct(finds):
    kept = []
    for find in finds:
        twin = next((other for other in kept if same(find.key or other.key, find.value, other.value)), None)
        if not twin:
            kept.append(find)
        elif find.quote and not twin.quote:
            twin.quote, twin.place = find.quote, find.place
            twin.sure = twin.sure or find.sure
    return kept


def combined(own, found, ruled):
    trusted = any(find.sure for find in own)
    return [*own, *(find for find in found or ruled or () if not trusted or find.reason not in WEAK)]


def decided(field, finds):
    if field.guard:
        reason = {ACCOUNT: 'account', SIGNATURE: 'signature', CONSENT: 'consent'}[field.guard]
        return True, reason
    if not finds:
        return False, 'empty'
    first = finds[0]
    if len(finds) > 1:
        return True, first.reason if first.reason == 'either' else 'conflict'
    if first.key and not fits(first.key, first.value):
        return True, 'wrong_number'
    if field.value and not same(first.key, field.value, first.value):
        return True, 'conflict'
    return not first.sure, '' if first.sure else first.reason


def choices_of(field, finds):
    if field.kind == 'check':
        return [{'text': ON, 'source': finds[0].source if finds else ''}, {'text': '', 'source': ''}]
    if field.kind in ('radio', 'choice') and len(field.options) <= MAX_CHOICES:
        return [*({'text': option, 'source': next((find.source for find in finds if find.value == option), '')} for option in field.options), {'text': '', 'source': ''}]
    known = [Find(field.value, 'before')] if field.value and not any(same(find.key, field.value, find.value) for find in finds) else []
    return [{'text': find.value, 'source': find.source} for find in [*finds, *known]] if len(finds) + len(known) > 1 else []


def item_of(form, field, finds):
    finds = [] if field.guard in (SIGNATURE, CONSENT) else distinct(finds)[:MAX_CHOICES]
    unsure, reason = decided(field, finds)
    value = finds[0].value if finds else field.value
    if field.kind == 'text' and form.capitals and '@' not in value:
        value = value.upper()
        for find in finds:
            find.value = find.value.upper() if '@' not in find.value else find.value
    first = finds[0] if finds else None
    proof = next((find for find in finds if find.place), first)
    size = form.sizes[field.page] if field.page < len(form.sizes) else None
    label = f'{field.label} · {field.row}' if field.row and field.label else field.label
    return {
        'id': field.id, 'kind': {'radio': 'choice'}.get(field.kind, field.kind), 'label': label, 'group': ' · '.join(part for part in (field.section, field.group) if part),
        'before': field.value if finds and not same(first.key, field.value, value) else '', 'value': value, 'unsure': unsure, 'reason': reason,
        'quote': proof.quote if proof else '', 'place': proof.place if proof else None, 'choices': choices_of(field, finds),
        'options': field.options if field.kind == 'choice' else [],
        'target': {'file': FORM, 'page': field.page + 1, 'box': field.rect or None, 'size': size, 'context': field.place or None},
    }


def items_of(form, finds):
    return [item_of(form, field, finds.get(field.id, [])) for field in form.fields]


def answers(review):
    return {item['id']: review.final(item) or '' for item in review.items if item['state'] in ('accepted', 'edited') and not review.blocked(item)}


def write_word(form_path, target, fields, values):
    document = word.open_word(form_path)
    written = word.write_values(document, fields, values)
    document.save(target)
    return written


def write_pdf(form_path, target, fields, values, flat):
    draft = f'{target}.work.pdf'
    shutil.copyfile(form_path, draft)
    with pdf.pymupdf.open(draft) as doc:
        written = pdf.write_values(doc, fields, values, flat)
        doc.save(target, garbage=3, deflate=True)
    os.remove(draft)
    return written
