import contextlib
import json
import os
import sys
import time

MOST_BYTES = 300 * 1024 * 1024
SMALL = 0.2


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def opened(path):
    import pymupdf
    if os.path.getsize(path) > MOST_BYTES:
        return pymupdf.open(path)
    with open(path, 'rb') as handle:
        return pymupdf.open(stream=handle.read(), filetype=os.path.splitext(path)[1].lstrip('.') or 'pdf')


def read(doc, page):
    page.get_text('dict')
    if doc.is_pdf:
        list(page.annots())
        list(page.widgets())
        page.get_images()


def draw(_doc, page):
    import pymupdf
    page.get_pixmap(matrix=pymupdf.Matrix(SMALL, SMALL))


def look(path, seconds):
    until = time.monotonic() + seconds
    with opened(path) as doc:
        send('opened')
        if doc.needs_pass:
            return
        with contextlib.suppress(Exception):
            doc.get_toc()
        for step in (read, draw):
            for number in range(doc.page_count):
                with contextlib.suppress(Exception):
                    step(doc, doc[number])
                send('page')
                if time.monotonic() > until:
                    return


def main():
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x8003)
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    send('ready')
    for line in sys.stdin:
        task = json.loads(line)
        with contextlib.suppress(Exception):
            look(task['path'], task['seconds'])
        with contextlib.suppress(Exception):
            pymupdf.TOOLS.store_shrink(100)
        send('done')


if __name__ == '__main__':
    main()
