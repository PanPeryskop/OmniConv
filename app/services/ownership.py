from .anki_decks import decks
from .job_registry import registry
from .library import library
from .live_lecture import live_lectures
from .recipes import recipes
from .reviews import reviews
from .step_jobs import step_jobs
from .translation.memory import glossaries, translation_memory

STORES = (registry, decks, library, recipes, live_lectures, step_jobs, reviews, glossaries, translation_memory)


def adopt(owner, target):
    for store in STORES:
        store.move_owner(owner, target)


def other_owners(target):
    return set().union(*(store.other_owners(target) for store in STORES))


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
