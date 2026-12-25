import os
import re
import shutil
import zipfile
from datetime import date
from decimal import Decimal

import openpyxl
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from ...utils.zip_stream import free_name
from ..file_table import HEAD, WARNING, plain
from ..forms.checks import full_iban, is_iban
from ..steps.documents import as_pdf
from ..story_pdf import write_pdf
from . import labels
from .model import CENT, XML
from .render import RATE_NAMES, invoice_html

INVOICES = ('file', 'kind', 'number', 'ksef', 'issued', 'sold', 'due', 'seller', 'seller_nip', 'buyer', 'buyer_nip', 'net', 'vat', 'gross', 'left', 'currency', 'account', 'look')
ITEMS = ('file', 'number', 'no', 'name', 'quantity', 'unit', 'price', 'rate', 'net', 'vat', 'gross', 'before')
WIDTHS = {'file': 28, 'kind': 22, 'number': 20, 'ksef': 38, 'seller': 34, 'buyer': 34, 'account': 36, 'look': 70, 'name': 46, 'rate': 12, 'price': 14, 'before': 12}
MAX_NAME = 90


def company_number(party):
    return party.nip or party.tax_id


def account_text(invoice):
    return ', '.join(full_iban(account.number) if is_iban(account.number) else account.number for account in invoice.factor or invoice.accounts)


def invoice_row(invoice, notes, language):
    return (
        invoice.file, labels.text(language, f'kind_{invoice.kind}') or labels.text(language, 'invoice'), invoice.number, invoice.ksef, invoice.issued, invoice.sold, invoice.last_due(),
        invoice.seller.name, company_number(invoice.seller), invoice.buyer.name, company_number(invoice.buyer), invoice.net_total(), invoice.vat_total(), invoice.total, invoice.left(),
        invoice.currency, account_text(invoice), '\n'.join(notes))


def item_row(invoice, line, language):
    rate = labels.rate(RATE_NAMES[line.rate], language) if line.rate in RATE_NAMES else f'{line.rate}%' if line.rate.isdigit() else line.rate
    price = line.price if line.price is not None else line.price_gross
    return invoice.file, invoice.number, line.number, line.name, line.quantity, line.unit, price, rate, line.net, line.vat, line.gross, labels.text(language, 'yes') if line.before else ''


def heading(key, language):
    if key in ('seller_nip', 'buyer_nip'):
        return f'{labels.text(language, key.partition("_")[0])}: {labels.text(language, "nip")}'
    return labels.text(language, key)


def write_cell(cell, value):
    if isinstance(value, Decimal):
        cell.value = value
        cell.number_format = '#,##0.00' if value == value.quantize(CENT) else '#,##0.00######'
    elif isinstance(value, date):
        cell.value = value
        cell.number_format = 'yyyy-mm-dd'
    elif value:
        plain(cell, value)


def write_sheet(sheet, keys, rows, language):
    for column, key in enumerate(keys, 1):
        cell = sheet.cell(1, column)
        plain(cell, heading(key, language))
        cell.font, cell.fill = Font(bold=True), HEAD
        sheet.column_dimensions[get_column_letter(column)].width = WIDTHS.get(key, 15)
    for number, row in enumerate(rows, 2):
        for column, value in enumerate(row, 1):
            write_cell(sheet.cell(number, column), value)
    sheet.freeze_panes = 'B2'
    sheet.auto_filter.ref = f'A1:{get_column_letter(len(keys))}{sheet.max_row}'


def write_excel(path, invoices, notes, language):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = labels.text(language, 'invoices')
    write_sheet(sheet, INVOICES, [invoice_row(invoice, notes.get(index, ()), language) for index, invoice in enumerate(invoices)], language)
    for number in range(2, len(invoices) + 2):
        cell = sheet.cell(number, len(INVOICES))
        if cell.value:
            cell.fill, cell.alignment = WARNING, Alignment(wrap_text=True, vertical='top')
    items = [item_row(invoice, line, language) for invoice in invoices for line in invoice.lines]
    if items:
        write_sheet(book.create_sheet(labels.text(language, 'lines')), ITEMS, items, language)
    book.save(path)


def pdf_name(invoice, language):
    said = ' '.join(filter(None, (labels.text(language, 'invoice'), invoice.number, invoice.seller.name))) if invoice.number else os.path.splitext(invoice.file)[0]
    return f'{" ".join(re.sub(r"[^\w .-]", "-", said).split())[:MAX_NAME].strip(" .-") or "invoice"}.pdf'


def write_invoice(invoice, path, language):
    if invoice.source == XML:
        write_pdf(invoice_html(invoice, language), path)
    elif invoice.pages.lower().endswith('.pdf'):
        shutil.copyfile(invoice.pages, path)
    else:
        as_pdf([invoice.pages], path)


def write_zip(path, invoices, folder, language, on_done):
    used, page = set(), os.path.join(folder, 'invoice.pdf')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for number, invoice in enumerate(invoices, 1):
            write_invoice(invoice, page, language)
            archive.write(page, free_name(pdf_name(invoice, language), used))
            on_done(number)
