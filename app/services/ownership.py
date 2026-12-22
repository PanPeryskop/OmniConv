from .anki_decks import decks
from .job_registry import registry
from .library import library
from .live_lecture import live_lectures
from .recipes import recipes


def adopt(owner, target):
    registry.move_owner(owner, target)
    decks.move_owner(owner, target)
    library.move_owner(owner, target)
    recipes.move_owner(owner, target)
    live_lectures.move_owner(owner, target)


def other_owners(target):
    return registry.other_owners(target) | decks.other_owners(target) | library.other_owners(target)


def other_data(target):
    return {
        'jobs': registry.count_others(target),
        'decks': decks.count_others(target),
        'library': library.count_others(target),
    }


def adopt_all(target):
    owners = other_owners(target)
    for owner in owners:
        adopt(owner, target)
    return owners
