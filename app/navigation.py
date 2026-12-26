from dataclasses import dataclass
from functools import cache

from .services.formats import INPUTS, TRANSLATE_ONLY


def extensions_of(*groups):
    known = INPUTS if groups else {**INPUTS, **TRANSLATE_ONLY}
    return [extension for group in groups or known for extension in known[group]]


def _repairable():
    from .services.steps.documents import REPAIRABLE
    return REPAIRABLE


def _checked():
    from .services.sending import CHECKED
    return CHECKED


@cache
def _joined(takes):
    return ','.join(f'.{extension}' for extension in takes())


@dataclass(frozen=True)
class Page:
    path: str
    name: str
    text: str
    tab: str = ''
    takes: callable = None
    many: bool = False
    inside: tuple = ()

    @property
    def label(self):
        return self.tab or self.name

    @property
    def accepts(self):
        return _joined(self.takes) if self.takes else ''

    def holds(self, path):
        return path == self.path or any(path == page.path or path.startswith(f'{page.path}/') for page in self.inside)


@dataclass(frozen=True)
class Section:
    name: str
    text: str
    icon: str
    pages: tuple
    group: str = ''

    def holds(self, path):
        return any(page.holds(path) for page in self.pages)


SECTIONS = (
    Section('nav_files', 'Files', '<path d="M3 7a2 2 0 012-2h4l2 2.5h8a2 2 0 012 2V17a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>', (
        Page('/', 'nav_convert', 'Convert', takes=extensions_of),
        Page('/compress', 'compress_btn', 'Compress', takes=lambda: extensions_of('video', 'audio', 'image', 'pdf')),
        Page('/photo', 'nav_photo', 'Photos', tab='tab_photo', takes=lambda: extensions_of('image'), many=True),
        Page('/repair', 'nav_repair', 'Repair', tab='tab_repair', takes=_repairable, many=True),
        Page('/check', 'nav_check', 'Before you send', tab='tab_check', takes=_checked, many=True),
        Page('/recipes', 'nav_recipes', 'Workflows', takes=extensions_of, many=True),
    )),
    Section('nav_documents', 'PDF & documents', '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/>', (
        Page('/pdf', 'pdf_btn', 'PDF'),
        Page('/scan', 'nav_scan', 'Scans', inside=(Page('/pile', 'nav_pile', 'Pile of scans'),)),
        Page('/forms', 'nav_forms', 'Forms', tab='tab_forms'),
        Page('/invoices', 'nav_invoices', 'Invoices'),
        Page('/letters', 'nav_letters', 'Letters', tab='tab_letters'),
        Page('/table', 'nav_table', 'Tables', tab='tab_table'),
        Page('/compare', 'nav_compare', 'Compare'),
        Page('/listen', 'nav_listen', 'Read aloud'),
    )),
    Section('nav_recordings', 'Recordings', '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v3"/>', (
        Page('/recordings', 'nav_recordings', 'Recordings', takes=lambda: extensions_of('audio', 'video'), many=True),
    )),
    Section('nav_download', 'Download', '<path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><path d="M7 10l5 5 5-5M12 15V3"/>', (
        Page('/youtube', 'youtube_btn', 'Web Video'),
        Page('/sharepoint', 'sharepoint_btn', 'SharePoint'),
    )),
    Section('nav_library', 'Chat with files', '<path d="M4 5a2 2 0 012-2h14v15H6a2 2 0 00-2 2z"/><path d="M4 20a2 2 0 002 2h14v-4M9 8h6M9 12h4"/>', (
        Page('/chat', 'nav_library', 'Chat with files'),
    ), group='start_learn'),
    Section('anki_btn', 'Anki', '<rect x="3" y="7" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 012 2v12"/>', (
        Page('/anki', 'anki_btn', 'Anki'),
    ), group='start_learn'),
    Section('jobs_title', 'Jobs', '<path d="M9 6h12M9 12h12M9 18h12"/><path d="M3 6l1 1 2-2M3 12l1 1 2-2M3 18l1 1 2-2"/>', (
        Page('/jobs', 'jobs_title', 'Jobs'),
        Page('/dashboard', 'stats_btn', 'Stats'),
    )),
)


def section_of(path):
    return next((section for section in SECTIONS if section.holds(path)), None)


def site_map():
    groups = {}
    for section in SECTIONS:
        groups.setdefault(section.group or section.name, []).extend([page.name, page.path] for listed in section.pages for page in (listed, *listed.inside))
    return list(groups.items())
