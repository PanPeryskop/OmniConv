from collections import defaultdict

from ..font_match import family_key
from ..pdf_typeset import EditContext, FontPicker, covers

ORDINARY = {
    'sans': ('Arial', 'Calibri', 'Verdana', 'Tahoma', 'Segoe UI', 'Trebuchet MS', 'Arial Narrow', 'Liberation Sans', 'Carlito', 'DejaVu Sans'),
    'serif': ('Times New Roman', 'Cambria', 'Georgia', 'Garamond', 'Palatino Linotype', 'Book Antiqua', 'Liberation Serif', 'Caladea', 'DejaVu Serif'),
    'mono': ('Courier New', 'Consolas', 'Liberation Mono', 'DejaVu Sans Mono'),
}
SAMPLE = 'aeinorstlmcdupkzwyghbf'
OTHER_KIND = 0.03
OLD_DIGITS = 0.01


class PlainPicker(FontPicker):
    def sources(self, run):
        if not run.get('f'):
            return super().sources(run)
        source, look = int(run['f']), (bool(run.get('b')), bool(run.get('i')))
        entry, quality = self.ctx.match(source, *look, str(run.get('t') or ''))
        if quality == 'exact':
            return super().sources(run)
        needed = self.ctx.needed.get((source, *look), set())
        for font, xref in self.originals(run):
            if all(self.has(font, xref, char) for char in needed):
                return [(font, xref, covers(font))]
        font = self.ctx.library.font(entry) if quality == 'metric' else self.ctx.ordinary(source, *look)
        return [(font, source, covers(font))] if font else super().sources(run)


class TranslationContext(EditContext):
    def __init__(self, document):
        super().__init__(document, final=True)
        self.needed = defaultdict(set)
        self.chosen = {}

    def picker(self, page):
        return PlainPicker(self, page)

    def need(self, runs):
        for run in runs:
            if run.get('f'):
                self.needed[int(run['f']), bool(run.get('b')), bool(run.get('i'))] |= {char for char in run['t'] if not char.isspace()}

    def relatives(self, xref):
        name = (self.profile(xref) or {}).get('name_family')
        return [key for key in self.needed if key[0] == xref or name and (self.profile(key[0]) or {}).get('name_family') == name]

    def distance(self, key, family):
        original, entry = self.program(key[0])[0], self.library.styled(family_key(family), *key[1:])
        font = self.library.font(entry) if entry else None
        if not font:
            return None
        letters = [char for char in SAMPLE if original and original.has_glyph(ord(char)) and original.glyph_advance(ord(char)) > 0]
        return sum(abs(font.glyph_advance(ord(char)) - original.glyph_advance(ord(char))) for char in letters) / len(letters) if letters else 0

    def ordinary(self, xref, bold, italic):
        name = (self.profile(xref) or {}).get('name_family') or xref
        if name not in self.chosen:
            self.library.load()
            profile, keys, best = self.profile(xref) or {}, self.relatives(xref) or [(xref, bold, italic)], None
            sure = 1 if profile.get('panose') else 0.1
            for kind, families in ORDINARY.items():
                for place, family in enumerate(families):
                    away = [self.distance(key, family) for key in keys]
                    if None in away:
                        continue
                    total = sum(away) / len(away) + OTHER_KIND * sure * (kind != profile.get('kind')) + OLD_DIGITS * (family == 'Georgia') + place * 0.0001
                    if best is None or total < best[0]:
                        best = total, family
            self.chosen[name] = best[1] if best else None
        entry = self.library.styled(family_key(self.chosen[name]), bold, italic) if self.chosen[name] else None
        return self.library.font(entry) if entry else None
