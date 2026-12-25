import json
import logging
import os
import threading
import time

from ...utils.exceptions import CodedError
from ...utils.protect import read_protected, write_protected
from ..forms.checks import full_iban, is_iban
from .checks import key_of

logger = logging.getLogger(__name__)

FILE = 'invoice-accounts.bin'
MAX_ENTRIES = 20000
LOST = '.unreadable'


def used_accounts(invoice):
    return list(dict.fromkeys(full_iban(account.number) for account in invoice.factor or invoice.accounts if is_iban(account.number)))


class AccountHistory:
    def __init__(self):
        self.path = None
        self.lock = threading.RLock()
        self.known = None

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), FILE)
        self.known = None

    def load(self):
        with self.lock:
            if self.known is not None:
                return self.known
            if not os.path.exists(self.path):
                return []
            try:
                entries = json.loads(read_protected(self.path))['entries']
                self.known = [{key: str(entry[key]) for key in ('company', 'name', 'number', 'account', 'issued')} for entry in entries]
            except PermissionError:
                raise CodedError('err_invoice_history_busy', 'The account history cannot be opened now') from None
            except (OSError, ValueError, KeyError, TypeError) as error:
                aside = f'{self.path}.{int(time.time())}{LOST}'
                try:
                    os.replace(self.path, aside)
                except OSError:
                    raise CodedError('err_invoice_history_busy', 'The account history cannot be opened now') from None
                logger.error('The account history could not be read (%s). The file was put aside as %s', type(error).__name__, os.path.basename(aside))
                raise CodedError('err_invoice_history_lost', 'The account history cannot be read on this computer') from None
            return self.known

    def remember(self, invoices):
        with self.lock:
            entries = list(self.load())
            seen = {(entry['company'], entry['number'], entry['account']) for entry in entries}
            added = 0
            for invoice in invoices:
                key = key_of(invoice)
                for account in used_accounts(invoice) if key else ():
                    if (*key, account) in seen:
                        continue
                    seen.add((*key, account))
                    entries.append({'company': key[0], 'name': invoice.seller.name[:200], 'number': key[1], 'account': account, 'issued': invoice.issued.isoformat() if invoice.issued else ''})
                    added += 1
            if len(entries) > MAX_ENTRIES:
                raise CodedError('err_invoice_history_full', 'The account history is full', max=MAX_ENTRIES)
            if added:
                draft = f'{self.path}.new'
                write_protected(draft, json.dumps({'entries': entries}, ensure_ascii=False).encode())
                os.replace(draft, self.path)
                self.known = entries
            return added

    def compare(self, invoice):
        key, accounts = key_of(invoice), used_accounts(invoice)
        if not key or not accounts:
            return {'state': 'unknown', 'count': 0, 'saved': False}
        own = [entry for entry in self.load() if entry['company'] == key[0]]
        if not own:
            return {'state': 'first', 'count': 0, 'saved': False}
        saved = {entry['account'] for entry in own if entry['number'] == key[1]}
        known = {entry['account'] for entry in own}
        other = any(account not in known for account in accounts)
        numbers = {entry['number'] for entry in own if other or entry['account'] in accounts}
        return {'state': 'other' if other else 'same', 'count': len(numbers - {key[1]} or numbers), 'saved': set(accounts) <= saved, 'again': bool(saved)}

    def size(self):
        entries = self.load()
        return {'invoices': len({(entry['company'], entry['number']) for entry in entries}), 'companies': len({entry['company'] for entry in entries})}

    def files(self):
        folder, name = os.path.split(self.path)
        return [os.path.join(folder, item) for item in os.listdir(folder) if item.startswith(name)] if os.path.isdir(folder) else []

    def trouble(self):
        try:
            self.load()
        except CodedError as error:
            if error.code == 'err_invoice_history_busy':
                return 'busy'
        return 'lost' if any(path.endswith(LOST) for path in self.files()) else ''

    def seen(self):
        with self.lock:
            for path in self.files():
                if path.endswith(LOST):
                    os.replace(path, f'{path.removesuffix(LOST)}.old')

    def clear(self):
        with self.lock:
            self.known = None
            found = self.files()
            for path in found:
                os.remove(path)
            return bool(found)


accounts = AccountHistory()
