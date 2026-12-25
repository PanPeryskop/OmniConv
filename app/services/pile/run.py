import json
import os

from .. import reviews
from ..steps.core import Context
from . import model
from .borders import borders_of, groups_of, know
from .gather import gather, starts_in
from .names import name_of
from .order import suggestions
from .reading import read_pages
from .write import write_all

KIND = 'pile'
READING, ASKING = 0.85, 0.15
MOST_FIRST_LINE = 80


def described(page, facts):
    known = facts.get(page.index)
    return {
        'width': page.size[0], 'height': page.size[1], 'turn': page.turn, 'blank': page.blank, 'unread': page.unread, 'name': name_of(known) if known else '',
        'text': (page.lines[0].text if page.lines else '')[:MOST_FIRST_LINE],
    }


def pile_data(pages, facts, borders, names, offered):
    groups = [{'name': names.get(group[0]) or name_of(facts[group[0]]), 'pages': group, 'named': False} for group in groups_of(pages, borders)]
    return {
        'pages': [described(page, facts) for page in pages], 'suggestions': offered,
        'borders': {str(item.after): {'before': item.before, 'cut': item.cut, 'unsure': item.unsure, 'source': item.source, 'doubt': item.doubt, 'reasons': item.reasons} for item in borders},
        'state': {'groups': groups, 'trash': [page.index for page in pages if page.blank], 'turns': {str(page.index): page.turn for page in pages if page.turn}},
    }


def split_pile(items, context):
    stack = context.unit(['stack'], lambda path: gather(items, path, context), file='stack.pdf')
    with context.part(0, READING):
        pages = read_pages(stack, context)
    facts = know(pages)
    borders, names = borders_of(pages, facts, starts_in(stack)), {}
    with context.part(READING, ASKING):
        if model.ready_model():
            asking = model.Asking(context.hold(model.PileReader()), context, len(pages))
            with context.part(0, 0.4):
                model.decide_borders(asking, borders, pages)
            with context.part(0.4, 0.6):
                names = model.better_names(asking, groups_of(pages, borders), pages, facts)
        else:
            context.note('note_pile_alone')
    unread = sum(page.unread for page in pages)
    context.note('note_pile_unread', unread)
    layer = context.target('layer.json')
    with open(layer, 'w', encoding='utf-8') as handle:
        json.dump({str(page.index): page.layer for page in pages if page.layer}, handle, ensure_ascii=False)
    title = os.path.splitext(items[0].name)[0] + (f' +{len(items) - 1}' if len(items) > 1 else '')
    context.review(KIND, title, [], {'stack': (stack, 'stack.pdf'), 'layer': (layer, 'layer.json')}, pile_data(pages, facts, borders, names, suggestions(pages, facts)), [note for note in context.notes if note['count']])
    return []


def apply(review, folder):
    made, name, _summary = write_all(review.files['stack']['path'], review.data['state'], folder, review.title, 'PDF', Context(folder, review.language))
    return made, name


reviews.register(KIND, apply)
