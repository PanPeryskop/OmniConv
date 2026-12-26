import json
import logging
import os
import threading
import time
import uuid

from ...utils.exceptions import CodedError
from ...utils.protect import read_protected, write_protected
from .checks import date_of_pesel, day_of, fits, full_iban

logger = logging.getLogger(__name__)

FILE = 'my-details.bin'
RELATIONS = ('self', 'spouse', 'child', 'company', 'other')
KEYS = (
    'first_name', 'second_name', 'surname', 'maiden_name', 'pesel', 'nip', 'regon', 'krs', 'id_card', 'passport', 'birth_date', 'birth_place', 'citizenship',
    'father_name', 'mother_name', 'street', 'house', 'flat', 'postcode', 'town', 'post', 'commune', 'county', 'region', 'country', 'phone', 'email', 'iban', 'bank',
    'company', 'tax_office',
)
MAX_PROFILES = 20
MAX_VALUE = 200


def checked_profile(raw):
    if not isinstance(raw, dict) or raw.get('relation') not in RELATIONS:
        raise CodedError('err_form_details', 'These details cannot be saved')
    given = raw.get('details') if isinstance(raw.get('details'), dict) else {}
    details = {key: ' '.join(given[key].split())[:MAX_VALUE] for key in KEYS if isinstance(given.get(key), str) and given[key].strip()}
    known = raw.get('id')
    return {'id': known if isinstance(known, str) and known.isalnum() and len(known) <= 32 else uuid.uuid4().hex, 'relation': raw['relation'], 'details': details}


def problems(profile):
    details = profile['details']
    wrong = [key for key, value in details.items() if not fits(key, value)]
    born = date_of_pesel(details.get('pesel', '')) if 'pesel' not in wrong else None
    if born and 'birth_date' in details and 'birth_date' not in wrong and day_of(details['birth_date']) != born:
        wrong.append('birth_date')
    return wrong


def joined(*parts, glue=' '):
    return glue.join(part for part in parts if part)


def all_details(profile):
    found = dict(profile['details'])
    wrong = problems(profile)
    get = lambda key: found.get(key, '')
    if 'birth_date' not in found and 'pesel' in found and 'pesel' not in wrong:
        found['birth_date'] = date_of_pesel(found['pesel']).isoformat()
    if 'iban' in found:
        found['iban'] = full_iban(found['iban'])
    house = joined(get('house'), get('flat'), glue='/')
    found.update({
        'full_name': joined(get('first_name'), get('surname')), 'surname_name': joined(get('surname'), get('first_name')),
        'street_house': joined(get('street') or get('town') if house else get('street'), house), 'postcode_town': joined(get('postcode'), get('post') or get('town')),
    })
    found['address'] = joined(found['street_house'], found['postcode_town'], glue=', ') if found['postcode_town'] else ''
    if profile['relation'] == 'company':
        found['full_name'] = found['full_name'] or get('company')
        found['company_nip'] = get('nip')
    return {key: value for key, value in found.items() if value and key not in wrong}


class Profiles:
    def __init__(self):
        self.path = None
        self.lock = threading.RLock()

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), FILE)

    def load(self):
        with self.lock:
            if not os.path.exists(self.path):
                return []
            try:
                return json.loads(read_protected(self.path))['profiles']
            except (OSError, ValueError, KeyError, TypeError) as error:
                aside = f'{self.path}.{int(time.time())}.unreadable'
                os.replace(self.path, aside)
                logger.error('The saved details could not be read (%s). The file was put aside as %s', type(error).__name__, os.path.basename(aside))
                raise CodedError('err_form_details_lost', 'The saved details cannot be read on this computer') from None

    def save(self, raw):
        if not isinstance(raw, list) or len(raw) > MAX_PROFILES:
            raise CodedError('err_form_details', 'These details cannot be saved')
        profiles = [checked_profile(item) for item in raw]
        if len({profile['id'] for profile in profiles}) != len(profiles):
            raise CodedError('err_form_details', 'These details cannot be saved')
        with self.lock:
            if not profiles:
                self.clear()
                return []
            draft = f'{self.path}.new'
            write_protected(draft, json.dumps({'profiles': profiles}, ensure_ascii=False).encode())
            os.replace(draft, self.path)
        return profiles

    def clear(self):
        with self.lock:
            folder, name = os.path.split(self.path)
            found = [item for item in os.listdir(folder) if item.startswith(name)] if os.path.isdir(folder) else []
            for item in found:
                os.remove(os.path.join(folder, item))
            return bool(found)


profiles = Profiles()
