from ..library import library
from ..library_search import UNREADABLE, added_on, library_search
from ..study import StudyWriter
from .drafts import SCOPE, key_of
from .reading import read_file


class Material:
    def __init__(self):
        self.sentences, self.files, self.unsearched, self.left_out, self.stamps = [], [], [], [], {}

    def about(self):
        return {'files': self.files, 'unsearched': self.unsearched, 'left_out': self.left_out}


class Gatherer(StudyWriter):
    def __init__(self, units=None):
        super().__init__()
        self.units = units

    def ask(self, response_format, response_schema, system, user, limit):
        key = key_of(system, user)
        known = self.units.find(SCOPE, key) if self.units else None
        if known is None:
            known = self.reply(response_format, response_schema, system, user, limit)
            if self.units:
                self.units.keep(SCOPE, key, known)
        return known

    def collect(self, owner, files=None, everything=()):
        from ..anki_decks import decks
        material = Material()
        state = library_search.files(owner, files, self.check_cancelled)
        self.step('reading', 0, len(state), 20)
        for number, (file_id, status, stamp, title) in enumerate(state, 1):
            self.check_cancelled()
            source = library.source(file_id, owner) or decks.source(file_id, owner) if status not in UNREADABLE else None
            if source:
                sentences, left_out = read_file(title, file_id, source['path'], source['material'], added_on(file_id), file_id in everything)
                material.sentences += sentences
                material.files.append({'file_id': file_id, 'file': title})
                material.stamps[file_id] = stamp
                material.left_out += [{'file_id': file_id, 'file': title}] if left_out else []
            if status != 'ready':
                material.unsearched.append({'file_id': file_id, 'file': title, 'reason': status})
            self.step('reading', number, len(state), 20)
        return material
