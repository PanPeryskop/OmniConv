import re
from dataclasses import dataclass

from ...utils.exceptions import CodedError
from . import limits
from .inflate import CUT, WHOLE, WRAPPED, inflate

OBJECT = re.compile(rb'(?<![0-9])(\d{1,10})[ \t\r\n\0]+(\d{1,5})[ \t\r\n\0]+obj\b')
ENDING = re.compile(rb'\bendobj\b|\bstream(?:\r\n|\n|\r)')
STREAM_END = re.compile(rb'[\r\n]{0,2}endstream')
LENGTH = re.compile(rb'/Length\s+(\d+)(?!\s+\d+\s+R)')
FILTER = re.compile(rb'/Filter\s*(/\w+|\[[^\]]*\])')
SETTINGS = re.compile(rb'/(?:Filter|DecodeParms|DP|F)\s*(?:/\w+|\[[^\]]*\]|<<[^<>]*>>)|/Length\s+\d+(?:\s+\d+\s+R)?')
LOCKED = re.compile(rb'/Encrypt\s*(?:\d+\s+\d+\s+R|<<)')
REFERENCE = re.compile(rb'(\d+)\s+\d+\s+R\b')
KIDS = re.compile(rb'/Kids\s*\[([^\]]*)\]')
PARENT = re.compile(rb'/Parent\s+(\d+)\s+\d+\s+R')
PAGE, PAGES, CATALOG = (re.compile(rb'/Type\s*/' + name + rb'(?![A-Za-z])') for name in (b'Page', b'Pages', b'Catalog'))
INHERITED = ('Resources', 'MediaBox', 'CropBox', 'Rotate')
MAX_DICTIONARY = 4 * 1024 ** 2


@dataclass
class Item:
    number: int
    body: bytes
    start: int = -1
    stop: int = -1
    cut: bool = False

    @property
    def is_stream(self):
        return self.start >= 0

    def says(self, pattern):
        return re.search(pattern, self.body) is not None


def simple_flate(body):
    found = FILTER.search(body)
    return found is not None and found[1].strip(b'[] \r\n') == b'/FlateDecode'


class PdfObjects:
    def __init__(self, source, budget):
        self.source, self.budget, self.size = source, budget, len(source)
        self.items = {}
        self.locked = LOCKED.search(source) is not None
        place, count = 0, 0
        while not self.locked and (match := OBJECT.search(source, place)):
            count += 1
            if count > limits.MAX_OBJECTS:
                raise CodedError('err_repair_too_large', 'The file has too many parts')
            budget.check_time()
            place = self.take(int(match[1]), match.end())

    def take(self, number, start):
        ending = ENDING.search(self.source, start, min(self.size, start + MAX_DICTIONARY))
        another = OBJECT.search(self.source, start, ending.start() if ending else min(self.size, start + MAX_DICTIONARY))
        if another:
            return another.start()
        if not ending:
            return min(self.size, start + 1)
        body = self.source[start:ending.start()].strip()
        if ending[0] == b'endobj':
            self.items[number] = Item(number, body)
            return ending.end()
        begin, stop, cut = self.stream_range(body, ending.end())
        item = Item(number, body, begin, stop, cut)
        if item.says(rb'/Type\s*/ObjStm'):
            self.unpack(item)
        elif not item.says(rb'/Type\s*/XRef') and not (cut and number in self.items and not self.items[number].cut):
            self.items[number] = item
        return max(stop, start + 1)

    def stream_range(self, body, begin):
        known = LENGTH.search(body)
        if known and int(known[1]) <= self.size - begin and STREAM_END.match(self.source, begin + int(known[1])):
            return begin, begin + int(known[1]), False
        ending = STREAM_END.search(self.source, begin)
        return (begin, ending.start(), False) if ending else (begin, self.size, True)

    def data(self, item):
        if FILTER.search(item.body) is None:
            return self.source[item.start:item.stop], CUT if item.cut else WHOLE
        if not simple_flate(item.body) or item.says(rb'/Predictor\s+(?:[2-9]|1\d)'):
            return None, None
        found = inflate(self.source, item.start, item.stop, WRAPPED, self.budget, limits.MAX_PART)
        return found.data, found.state

    def unpack(self, item):
        count, first = re.search(rb'/N\s+(\d+)', item.body), re.search(rb'/First\s+(\d+)', item.body)
        data, _state = self.data(item)
        if not data or not count or not first or int(first[1]) > len(data):
            return
        first = int(first[1])
        numbers = [int(value) for value in re.findall(rb'\d+', data[:first])[:min(int(count[1]), limits.MAX_OBJECTS) * 2]]
        places = list(zip(numbers[::2], numbers[1::2]))
        for index, (number, place) in enumerate(places):
            stop = first + places[index + 1][1] if index + 1 < len(places) else None
            if len(self.items) >= limits.MAX_OBJECTS:
                raise CodedError('err_repair_too_large', 'The file has too many parts')
            if first + place < len(data) and (stop is None and _state == WHOLE or stop is not None and stop <= len(data)):
                self.items[number] = Item(number, data[first + place:stop].strip())

    def all(self, pattern):
        return [item for item in self.items.values() if not item.is_stream and pattern.search(item.body)]

    def page_order(self):
        pages = {item.number for item in self.all(PAGE)}
        nodes = {item.number for item in self.all(PAGES)}
        catalog = next((int(found[1]) for item in self.all(CATALOG) if (found := re.search(rb'/Pages\s+(\d+)', item.body))), None)
        tops = [catalog] if catalog in nodes else [number for number in nodes if not (PARENT.search(self.items[number].body) and int(PARENT.search(self.items[number].body)[1]) in nodes)]
        order, seen, whole = [], set(), len(tops) == 1 and catalog in nodes

        def walk(number, depth):
            nonlocal whole
            if number in seen or depth > limits.MAX_DEPTH:
                return
            seen.add(number)
            if number in nodes:
                kids = KIDS.search(self.items[number].body)
                for kid in REFERENCE.findall(kids[1]) if kids else ():
                    walk(int(kid), depth + 1)
            else:
                whole = whole and (number in pages or number not in self.items)
                order.append(number)

        for number in tops:
            walk(number, 0)
        known = [number for number in order if number in pages]
        loose = [number for number in pages if number not in known]
        if len(known) < len(order) or not whole:
            order += loose
        counts = [int(found[1]) for number in tops if (found := re.search(rb'/Count\s+(\d+)', self.items[number].body))]
        return order, pages, whole and counts == [len(order)]

    def written(self, extra=()):
        made, places = [b'%PDF-1.7\n'], {}
        size = len(made[0])

        def add(number, body):
            nonlocal size
            block = b'%d 0 obj\n%s\nendobj\n' % (number, body)
            places[number] = size
            made.append(block)
            size += len(block)

        for item in self.items.values():
            add(item.number, self.stream_body(item) if item.is_stream else item.body)
        for number, body in extra:
            add(number, body)
        top = max(places) + 1
        made.append(b'xref\n0 1\n0000000000 65535 f \n' + b''.join(b'%d 1\n%010d 00000 n \n' % (number, place) for number, place in sorted(places.items())))
        made.append(b'trailer\n<</Size %d/Root %d 0 R>>\nstartxref\n%d\n%%%%EOF\n' % (top, extra[-1][0], size))
        return b''.join(made)

    def stream_body(self, item):
        data, body = self.source[item.start:item.stop], item.body
        self.budget.spend(len(data))
        if item.cut and simple_flate(body) and not item.says(rb'/Subtype\s*/Image'):
            opened, _state = self.data(item)
            if opened is not None:
                data = opened[:max(opened.rfind(b'\n'), 0)] or opened
                return b'%s/Length %d>>\nstream\n%s\nendstream' % (SETTINGS.sub(b'', body).rstrip().removesuffix(b'>>'), len(data), data)
        body = LENGTH.sub(b'', re.sub(rb'/Length\s+\d+\s+\d+\s+R', b'', body))
        return b'%s/Length %d>>\nstream\n%s\nendstream' % (body.rstrip().removesuffix(b'>>'), len(data), data)
