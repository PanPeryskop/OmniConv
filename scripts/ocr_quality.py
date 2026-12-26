import argparse
import json
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psutil

from app.services import OCRService
from app.services.ocr.models import page_models
from tests.ocr_samples import hard, measure, pages, pictures, readers

MEGABYTE = 1024 * 1024


class MemoryPeak:
    def __init__(self):
        self.process = psutil.Process()
        self.peak = 0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def watch(self):
        while not self.stopped.wait(0.05):
            self.peak = max(self.peak, self.process.memory_info().rss)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stopped.set()
        self.thread.join()


def page_size(path):
    import pymupdf
    with pymupdf.open(path) as document:
        return [round(document[0].rect.width), round(document[0].rect.height)]


def check(sample, variant, target, options, folder, keep):
    source = Path(folder, f'{sample.name}-{variant}.jpg')
    if not source.exists():
        if sample.name in hard.names():
            pictures.write(sample.document[0], variant, source, 0, hard.dots(sample.name))
        else:
            pictures.write(sample.document[0], variant, source, pages.names().index(sample.name))
    made = Path(keep or folder, f'{sample.name}-{variant}.{target}')
    read = OCRService._rapid_raw
    lines = []

    def remembered(self, *args, **kwargs):
        items = read(self, *args, **kwargs)
        lines[:] = [item[0] for item in items]
        return items

    started = time.perf_counter()
    with mock.patch.object(OCRService, '_rapid_raw', remembered):
        OCRService().convert(str(source), str(made), target, dict(options))
    seconds = time.perf_counter() - started
    found = readers.READERS[target](str(made))
    result = {'name': sample.name, 'variant': variant, 'seconds': round(seconds, 2), **measure.compare(sample.blocks, found)}
    lost = measure.lost_lines(lines, found)
    result |= {'lost_lines': len(lost), 'lost': lost}
    if target == 'pdf':
        result['size'] = page_size(made)
    return result


def groups(results):
    found = {variant: [result for result in results if result['variant'] == variant] for variant in pictures.VARIANTS}
    for kind in (*pages.MAKERS, *hard.MAKERS):
        found[kind] = [result for result in results if result['name'].startswith(f'{kind}-')]
    return {name: measure.summary(values) for name, values in found.items() if values}


def show(before, after):
    for group, values in after.items():
        print(f'\n{group} ({values["pages"]})')
        for name in (name for name in values if name != 'pages'):
            old = before.get(group, {}).get(name)
            print(f'  {name:24}{"" if old is None else old:>10}{"" if old is None else " -> ":>4}{values[name]:>10}')


def main():
    parser = argparse.ArgumentParser(description='Measures text recognition on generated pages')
    parser.add_argument('--target', choices=sorted(readers.READERS), default='docx')
    parser.add_argument('--quality', choices=('accurate', 'standard', 'fast'), default='accurate')
    parser.add_argument('--only', nargs='*', default=[])
    parser.add_argument('--variants', nargs='*', choices=pictures.VARIANTS, default=list(pictures.VARIANTS))
    parser.add_argument('--hard', action='store_true', help='long pages, small print, formulas, drawings and tables without lines')
    parser.add_argument('--samples', help='folder with pictures of the pages, made when missing')
    parser.add_argument('--keep', help='folder for the converted files')
    parser.add_argument('--save', help='JSON file for the results')
    parser.add_argument('--compare', help='JSON file with earlier results')
    parser.add_argument('--data', help='data folder with downloaded page layout models')
    options = parser.parse_args()
    if options.data:
        page_models.init_app(SimpleNamespace(config={'DATA_FOLDER': options.data}))
    for folder in filter(None, (options.samples, options.keep)):
        Path(folder).mkdir(parents=True, exist_ok=True)
    source = hard if options.hard else pages
    chosen = [name for name in source.names() if not options.only or any(part in name for part in options.only)]
    results = []
    with tempfile.TemporaryDirectory() as folder, MemoryPeak() as memory:
        for name in chosen:
            sample = source.sample(name)
            for variant in ('clean',) if options.hard else options.variants:
                result = check(sample, variant, options.target, {'ocr_quality': options.quality}, options.samples or folder, options.keep)
                results.append(result)
                print(f'{name:14}{variant:7}{result["seconds"]:7.1f} s  mistakes {measure.percent(result["mistakes"], result["characters"]):6.2f}%', flush=True)
    after = groups(results)
    before = json.loads(Path(options.compare).read_text(encoding='utf-8'))['groups'] if options.compare else {}
    show(before, after)
    print(f'\npeak memory {memory.peak // MEGABYTE} MB')
    if options.save:
        content = {'target': options.target, 'quality': options.quality, 'peak_megabytes': memory.peak // MEGABYTE, 'groups': after, 'results': results}
        Path(options.save).write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding='utf-8')
    dropped = measure.worse(before, after)
    for group, name, old, new in dropped:
        print(f'WORSE {group}: {name} {old} -> {new}')
    return 1 if dropped else 0


if __name__ == '__main__':
    raise SystemExit(main())
