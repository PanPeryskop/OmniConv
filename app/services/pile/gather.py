import json

import pymupdf

from ...utils.exceptions import CodedError
from ..formats import INPUTS
from ..pdf_tools import PdfTools
from ..steps.documents import convert_with

KINDS = ('pdf', *INPUTS['image'])
MOST_PAGES = 1000


def as_pdf(item, context):
    return item.path if item.extension == 'pdf' else convert_with(item, 'pdf', {}, context)[0].path


def gather(items, target, context):
    starts = []
    with pymupdf.open() as stack:
        for item in items:
            context.check()
            with PdfTools.open(as_pdf(item, context)) as part:
                if stack.page_count + part.page_count > MOST_PAGES:
                    raise CodedError('err_pile_long', 'Too many pages', max=MOST_PAGES)
                starts.append(stack.page_count)
                stack.insert_pdf(part)
        stack.set_metadata({'keywords': json.dumps(starts)})
        stack.save(target, garbage=1, deflate=True)


def starts_in(path):
    with pymupdf.open(path) as stack:
        return json.loads(stack.metadata['keywords'])
