import html
import os
import subprocess
from collections import deque

import numpy

from ..utils.processes import NO_WINDOW, start_child, stop_tree
from . import ffmpeg
from .speech import paragraphs, short_clock

WIDTH, HEIGHT, TILE = 320, 180, 10
COLUMNS, ROWS = WIDTH // TILE, HEIGHT // TILE
TILE_CHANGE = 6.0
PLAIN = 4.0
BUSY_SHARE = 0.25
NEW_SLIDE = 0.05
CALM = 0.02
CALM_SECONDS = 2
ADDED_SHARE = 0.9
MAX_SLIDES = 400
PAGE_WIDTH, MARGIN = 595, 36
MAX_PICTURE = 520
CSS = 'body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.45; } p { margin: 0 0 8pt 0; } .t { color: #777; font-size: 8.5pt; }'
FULL_WIDTH = 1600
SHARP = 2
STILL_SECONDS = 3
STILL_CHANGE = 20
INK_CHANGE = 60
CELL_WIDTH, CELL_HEIGHT = 8, 12
MIN_INK = 3
MIN_LETTERS = 3
LETTER_GAP = 5
REPEATED = 4
NEAR_SECONDS = 3


def tile_table(path, duration, on_share, stopped):
    command = [
        ffmpeg.ffmpeg_path(), '-v', 'error', '-nostdin', '-i', path, '-an', '-sn',
        '-vf', f'fps=1:start_time=0,scale={WIDTH * SHARP}:{HEIGHT * SHARP}:flags=area,format=gray', '-f', 'rawvideo', '-',
    ]
    means, spreads, edits, recent, size = [], [], [], deque(maxlen=2 * STILL_SECONDS + 1), WIDTH * HEIGHT * SHARP ** 2
    process = start_child(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    try:
        while not stopped():
            data = process.stdout.read(size)
            if len(data) < size:
                break
            frame = numpy.frombuffer(data, dtype=numpy.uint8).reshape(HEIGHT * SHARP, WIDTH * SHARP)
            recent.append(frame)
            box = edited(recent)
            if box and not (edits and edits[-1][0] >= len(means) - STILL_SECONDS and same_place(edits[-1][1], box)):
                edits.append((len(means) - STILL_SECONDS + 1, box))
            tiles = numpy.rint(frame.reshape(HEIGHT, SHARP, WIDTH, SHARP).mean(axis=(1, 3))).reshape(ROWS, TILE, COLUMNS, TILE)
            means.append(tiles.mean(axis=(1, 3)).ravel().astype(numpy.float32))
            spreads.append(tiles.std(axis=(1, 3)).ravel().astype(numpy.float32))
            on_share(len(means) / max(1, duration))
    finally:
        stop_tree(process)
        process.stdout.close()
    return numpy.array(means), numpy.array(spreads), edits


def edited(frames):
    if len(frames) <= 2 * STILL_SECONDS:
        return None
    old, new = frames[STILL_SECONDS - 1].astype(numpy.int16), frames[-STILL_SECONDS].astype(numpy.int16)
    strong = abs(old - new) > INK_CHANGE
    if not strong.any() or strong.mean() > NEW_SLIDE:
        return None
    before, after = (numpy.stack(part) for part in (list(frames)[:STILL_SECONDS], list(frames)[-STILL_SECONDS:]))
    strong &= (numpy.ptp(before, axis=0) < STILL_CHANGE) & (numpy.ptp(after, axis=0) < STILL_CHANGE)
    darker = cells(strong & (new < old)) >= MIN_INK
    lighter = cells(strong & (new > old)) >= MIN_INK
    both = darker & lighter
    for row in range(both.shape[0]):
        places = numpy.flatnonzero(both[row] | both[min(row + 1, both.shape[0] - 1)])
        for group in numpy.split(places, numpy.flatnonzero(numpy.diff(places) > LETTER_GAP) + 1):
            if len(group) >= MIN_LETTERS:
                return row, int(group[0]), int(group[-1])
    return None


def cells(mask):
    rows, columns = mask.shape[0] // CELL_HEIGHT, mask.shape[1] // CELL_WIDTH
    return mask[:rows * CELL_HEIGHT, :columns * CELL_WIDTH].reshape(rows, CELL_HEIGHT, columns, CELL_WIDTH).sum(axis=(1, 3))


def same_place(first, second):
    return abs(first[0] - second[0]) <= 1 and first[1] <= second[2] and second[1] <= first[2]


def with_edits(slides, edits):
    kept = [(second, box) for second, box in edits if sum(same_place(box, other) for _second, other in edits) < REPEATED]
    if len(kept) > max(12, 2 * len(slides)):
        return slides
    divided = list(slides)
    for second, _box in kept:
        if any(abs(slide['start'] - second) <= NEAR_SECONDS for slide in divided):
            continue
        place = max(index for index, slide in enumerate(divided) if slide['start'] <= second)
        slide = divided[place]
        divided[place:place + 1] = [
            {'start': slide['start'], 'picture': min(slide['picture'], second - 1)},
            {'start': second, 'picture': max(slide['picture'], second + 1)},
        ]
    return divided[:MAX_SLIDES]


def changed(means, spreads, first, second):
    return numpy.maximum(abs(means[first] - means[second]), abs(spreads[first] - spreads[second])) > TILE_CHANGE


def find_slides(means, spreads):
    count = len(means)
    if not count:
        return []
    moves = numpy.zeros((count, means.shape[1]), dtype=bool)
    if count > 1:
        moves[1:] = numpy.maximum(abs(numpy.diff(means, axis=0)), abs(numpy.diff(spreads, axis=0))) > TILE_CHANGE
    quiet = moves.mean(axis=0) < BUSY_SHARE if count > 20 else numpy.ones(means.shape[1], dtype=bool)
    if quiet.mean() < 0.2:
        quiet[:] = True
    calm = moves[:, quiet].mean(axis=1) < CALM
    slides, shown = [], None
    for second in range(count):
        if not calm[max(0, second - CALM_SECONDS + 1):second + 1].all():
            continue
        if shown is None:
            slides.append({'start': 0, 'picture': second})
            shown = second
            continue
        different = changed(means, spreads, shown, second) & quiet
        if different.sum() / quiet.sum() < NEW_SLIDE:
            slides[-1]['picture'] = second if not different.any() else slides[-1]['picture']
            continue
        added = (spreads[shown][different] < PLAIN).mean() >= ADDED_SHARE and different.sum() / quiet.sum() < 0.5
        if added:
            slides[-1]['picture'] = second
        else:
            begin = second
            while begin > slides[-1]['picture'] and (changed(means, spreads, begin - 1, second) & quiet).sum() / quiet.sum() < NEW_SLIDE:
                begin -= 1
            slides.append({'start': begin, 'picture': second})
        shown = second
    return slides[:MAX_SLIDES] or [{'start': 0, 'picture': count // 2}]


def picture_at(path, second, target):
    for moment in (second + 0.5, second, max(0, second - 1)):
        ffmpeg.run(['-ss', f'{moment:.2f}', '-i', path, '-frames:v', '1', '-vf', f"scale='min({FULL_WIDTH},iw)':-2", '-q:v', '3', target])
        if os.path.exists(target) and os.path.getsize(target):
            return True
    return False


def said_between(cues, start, end):
    return [cue for cue in cues if start <= (cue['start'] + cue['end']) / 2 < end]


def write_slides(path, slides, cues, pictures, stopped):
    import pymupdf
    with pymupdf.open() as doc:
        outline = []
        for number, (slide, picture) in enumerate(zip(slides, pictures, strict=True), 1):
            if stopped():
                return False
            with pymupdf.open(picture) as image:
                shape = image[0].rect
            width = min(PAGE_WIDTH - 2 * MARGIN, MAX_PICTURE * shape.width / shape.height)
            height = width * shape.height / shape.width
            left = (PAGE_WIDTH - width) / 2
            spoken = paragraphs(said_between(cues, slide['start'], slide['end']))
            body = f'<p class="t">{number}. {short_clock(slide["start"])} - {short_clock(slide["end"])}</p>' + ''.join(f'<p>{html.escape(block["text"])}</p>' for block in spoken)
            page_height = 842 if spoken else height + 2 * MARGIN + 24
            page = doc.new_page(width=PAGE_WIDTH, height=page_height)
            page.insert_image(pymupdf.Rect(left, MARGIN, left + width, MARGIN + height), filename=picture)
            outline.append([1, f'{number}. {short_clock(slide["start"])}', page.number + 1])
            write_text(doc, page, body, pymupdf.Rect(MARGIN, MARGIN + height + 10, PAGE_WIDTH - MARGIN, page_height - MARGIN + (20 if not spoken else 0)))
        doc.set_toc(outline)
        doc.save(path, garbage=3, deflate=True)
    return True


def write_text(doc, page, body, box):
    import pymupdf
    story = pymupdf.Story(html=body, user_css=CSS)
    more, first = True, True
    while more:
        with pymupdf.open() as part:
            more, _ = story.place(pymupdf.Rect(0, 0, box.width, box.height))
            made = story_page(story, box.width, box.height)
            with pymupdf.open('pdf', made) as written:
                part.insert_pdf(written)
            target = page if first else doc.new_page(width=PAGE_WIDTH, height=842)
            target.show_pdf_page(box, part, 0)
        first, box = False, pymupdf.Rect(MARGIN, MARGIN, PAGE_WIDTH - MARGIN, 842 - MARGIN)


def story_page(story, width, height):
    import io

    import pymupdf
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    device = writer.begin_page(pymupdf.Rect(0, 0, width, height))
    story.draw(device)
    writer.end_page()
    writer.close()
    return buffer.getvalue()
