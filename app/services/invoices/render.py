import html

from ..forms.checks import full_iban, is_iban
from ..forms.values import in_groups
from . import labels
from .model import ZERO

RIGHT = ' style="text-align: right"'
RATE_NAMES = {'zw': '7', 'oo': '10', 'np I': '8', 'np II': '9', 'np': '8', '0 KR': '6_1', '0 WDT': '6_2', '0 EX': '6_3'}


def grouped_account(number):
    return in_groups(full_iban(number)) if is_iban(number) else number


class Page:
    def __init__(self, invoice, language):
        self.invoice, self.language, self.parts = invoice, language, []

    def label(self, key, **values):
        return html.escape(labels.text(self.language, key, **values))

    def money(self, value):
        return html.escape(labels.money(value, self.language))

    def heading(self, key):
        self.parts.append(f'<h3>{self.label(key)}</h3>')

    def paragraph(self, name, value):
        if value:
            self.parts.append(f'<p><b>{name}:</b> {html.escape(str(value))}</p>')

    def fact(self, key, value):
        self.paragraph(self.label(key), value)

    def table(self, heads, rows, right=()):
        cell = lambda tag, index, text: f'<{tag}{RIGHT if index in right else ""}>{text}</{tag}>'
        lines = [''.join(cell('th', index, text) for index, text in enumerate(heads))]
        lines += [''.join(cell('td', index, text) for index, text in enumerate(row)) for row in rows]
        self.parts.append('<table>' + ''.join(f'<tr>{line}</tr>' for line in lines) + '</table>')

    def party(self, party):
        lines = [f'<b>{html.escape(party.name)}</b>', *map(html.escape, party.address)]
        if party.nip:
            lines.append(f'{self.label("nip")}: {html.escape(party.nip)}')
        if party.tax_id:
            lines.append(f'{self.label("tax_id")}: {html.escape(party.tax_id)}')
        return '<br/>'.join(line for line in [*lines, *map(html.escape, party.contact)] if line)

    def rate(self, line):
        if line.rate in RATE_NAMES:
            return html.escape(labels.rate(RATE_NAMES[line.rate], self.language))
        return html.escape(f'{line.rate}%' if line.rate.isdigit() else line.rate)

    def lines(self, lines, heading):
        if not lines:
            return
        self.heading(heading)
        gross = any(line.net is None and line.gross is not None for line in lines)
        columns = [
            ('no', lambda line: html.escape(line.number), any(line.number for line in lines), False),
            ('name', self.item, True, False),
            ('quantity', lambda line: html.escape(labels.quantity(line.quantity, self.language)), any(line.quantity is not None for line in lines), True),
            ('unit', lambda line: html.escape(line.unit), any(line.unit for line in lines), False),
            ('price_net', lambda line: self.money(line.price), any(line.price is not None for line in lines), True),
            ('price_gross', lambda line: self.money(line.price_gross), any(line.price_gross is not None for line in lines), True),
            ('discount', lambda line: self.money(line.discount), any(line.discount is not None for line in lines), True),
            ('rate', self.rate, any(line.rate for line in lines), False),
            ('net', lambda line: self.money(line.net), any(line.net is not None for line in lines), True),
            ('vat', lambda line: self.money(line.vat), any(line.vat is not None for line in lines), True),
            ('gross', lambda line: self.money(line.gross), gross or any(line.gross is not None for line in lines), True),
        ]
        used = [column for column in columns if column[2]]
        self.table([self.label(key) for key, *_rest in used], [[write(line) for _key, write, *_rest in used] for line in lines], {index for index, column in enumerate(used) if column[3]})

    def item(self, line):
        notes = [part for part in (labels.text(self.language, 'before') if line.before else '', line.codes) if part]
        return html.escape(line.name) + (f'<br/><i>{html.escape("; ".join(notes))}</i>' if notes else '')

    def summary(self):
        invoice = self.invoice
        if not invoice.parts:
            return
        self.heading('summary')
        converted = any(part.vat_pln is not None for part in invoice.parts)
        rows = [[html.escape(labels.rate(part.bucket, self.language)), self.money(part.net), self.money(part.vat), self.money(part.net + (part.vat or ZERO)), *([self.money(part.vat_pln)] if converted else [])] for part in invoice.parts]
        if len(rows) > 1:
            net, vat = invoice.net_total(), invoice.vat_total()
            rows.append([f'<b>{self.label("together")}</b>', self.money(net), self.money(vat), self.money(net + vat), *([''] if converted else [])])
        self.table([self.label(key) for key in ('rate', 'net', 'vat', 'gross', *(('vat_pln',) if converted else ()))], rows, {1, 2, 3, 4})

    def amounts(self):
        invoice = self.invoice
        with_currency = lambda value: f'{labels.money(value, self.language)} {invoice.currency}'.strip()
        if invoice.total is not None:
            self.parts.append(f'<h2>{self.label("total")}: {html.escape(with_currency(invoice.total))}</h2>')
        for reason, amount in invoice.settlement:
            self.paragraph(self.label('charges'), f'{reason}: {with_currency(amount)}')
        if invoice.to_pay is not None:
            self.fact('to_pay', with_currency(invoice.to_pay))
        if invoice.overpaid is not None:
            self.fact('overpaid', with_currency(invoice.overpaid))
        if invoice.order_total is not None:
            self.fact('order_total', with_currency(invoice.order_total))
        if invoice.rate is not None:
            self.fact('exchange', labels.number(invoice.rate, self.language))
        return with_currency

    def payment(self, with_currency):
        invoice, day = self.invoice, lambda value: labels.day(value, self.language)
        if not any((invoice.due, invoice.due_text, invoice.method, invoice.paid, invoice.paid_parts, invoice.accounts, invoice.factor)):
            return
        self.heading('payment')
        if invoice.paid:
            self.fact('paid', day(invoice.paid) or labels.text(self.language, 'yes'))
        for when, amount in invoice.paid_parts:
            self.fact('paid_part', ' '.join(filter(None, (with_currency(amount), day(when)))))
        if invoice.paid_parts and not invoice.paid and invoice.left() is not None:
            self.fact('left', with_currency(invoice.left()))
        self.fact('due', ', '.join(filter(None, [*map(day, invoice.due), invoice.due_text])))
        self.fact('method', labels.text(self.language, f'method_{invoice.method}') or invoice.method)
        for key, accounts in (('account', invoice.accounts), ('account_factor', invoice.factor)):
            for account in accounts:
                self.fact(key, ', '.join(filter(None, (grouped_account(account.number), account.bank, account.swift, account.about))))

    def rest(self):
        invoice = self.invoice
        if invoice.marks:
            self.fact('marks', ', '.join(labels.text(self.language, f'mark_{name}') for name in invoice.marks))
        if invoice.notes:
            self.heading('notes')
            self.parts += [f'<p>{html.escape(note)}</p>' for note in invoice.notes]
        if invoice.extra:
            self.heading('extra')
            for path, value in invoice.extra:
                self.paragraph(html.escape(labels.text(self.language, f'x_{path.rpartition(" › ")[2]}') or path), value)
            if invoice.more:
                self.parts.append(f'<p>{self.label("extra_more", count=invoice.more)}</p>')

    def build(self):
        invoice, day = self.invoice, lambda value: labels.day(value, self.language)
        title = labels.text(self.language, f'kind_{invoice.kind}') or labels.text(self.language, 'invoice')
        self.parts.append(f'<h1>{html.escape(f"{title} {invoice.number}")}</h1>')
        self.fact('issued', ', '.join(filter(None, (day(invoice.issued), invoice.place))))
        self.fact('sold', day(invoice.sold))
        if invoice.period:
            self.fact('period', ' – '.join(map(day, invoice.period)))
        self.fact('ksef', invoice.ksef)
        for number, when, ksef in invoice.corrected:
            self.fact('corrected', ', '.join(filter(None, (number, day(when), ksef))))
        self.fact('reason', invoice.reason)
        self.fact('advances', ', '.join(filter(None, invoice.advances)))
        self.table([self.label('seller'), self.label('buyer')], [[self.party(invoice.seller), self.party(invoice.buyer)]])
        for other in invoice.others:
            role = labels.text(self.language, f'role_{other.role}') or other.role or labels.text(self.language, 'other')
            self.parts.append(f'<p><b>{html.escape(role)}:</b> {self.party(other)}</p>')
        self.lines(invoice.lines, 'lines')
        self.lines(invoice.order, 'order')
        self.summary()
        with_currency = self.amounts()
        self.payment(with_currency)
        self.rest()
        self.parts.append(f'<p><i>{self.label("not_proof")}</i></p>')
        return ''.join(self.parts)


def invoice_html(invoice, language):
    return Page(invoice, language).build()
