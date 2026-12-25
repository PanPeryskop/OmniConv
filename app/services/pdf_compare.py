from collections import Counter

import pymupdf

from .comparing.finding import MAX_CHANGES, Finder, described, in_order
from .comparing.pictures import picture_changes, pictures
from .comparing.rules import GROUPS, judged
from .comparing.words import pages_of, share, texts_of

__all__ = ['compare', 'share']


def sheets(doc):
    return [{'ratio': round(page.rect.height / (page.rect.width or 1), 4)} for page in doc]


def compare(first, second, on_progress=lambda _share: None, check=lambda: None, read=({}, {})):
    with pymupdf.open(first) as old, pymupdf.open(second) as new:
        pages = [pages_of(old, read[0], check)]
        on_progress(0.25)
        pages.append(pages_of(new, read[1], check))
        on_progress(0.5)
        texts = texts_of(*pages)
        finder = Finder(*texts, check)
        changes = finder.changes()
        on_progress(0.8)
        if not any(read):
            changes += picture_changes(pictures(old, check), pictures(new, check))
        changes = in_order(judged(changes, *texts))
        return {
            'groups': {name: sum(item['group'] == name for item in changes) for name in GROUPS},
            'changes': changes[:MAX_CHANGES], 'total': len(changes), 'counts': dict(Counter(item['kind'] for item in changes)), **described(finder),
            'left': {'pages': sheets(old), 'words': len(texts[0].words)}, 'right': {'pages': sheets(new), 'words': len(texts[1].words)},
        }
