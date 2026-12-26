import io
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import parse_xml
from docx.shared import RGBColor
from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo
from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Cm, Pt

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
NAMES = (
    f'{W} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)
FOOTNOTES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes {NAMES}><w:footnote w:type="separator" w:id="0"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="1"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote><w:footnote w:id="2"><w:p><w:r><w:rPr>'
    '<w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r><w:r><w:t xml:space="preserve"> Regulamin z </w:t></w:r><w:r><w:rPr><w:b/></w:rPr>'
    '<w:t>2024 r.</w:t></w:r></w:p></w:footnote></w:footnotes>'
)
BOX = (
    '<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="2160000" cy="500000"/>'
    '<wp:docPr id="77" name="Pole 1"/><a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr txBox="1"/>'
    '<wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2160000" cy="500000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr><wps:txbx><w:txbxContent>'
    '<w:p><w:r><w:t>Ważna uwaga w ramce</w:t></w:r></w:p></w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>'
    '<mc:Fallback><w:pict><v:shape style="width:170pt;height:40pt"><v:textbox><w:txbxContent><w:p><w:r><w:t>Ważna uwaga w ramce</w:t></w:r></w:p></w:txbxContent></v:textbox>'
    '</v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>'
)


def raw(text):
    at = min(place for place in (text.find('>'), text.find('/>')) if place >= 0)
    return parse_xml(f'{text[:at]} {NAMES}{text[at:]}')


def add(paragraph, *items):
    for item in items:
        paragraph._p.append(raw(item))
    return paragraph


def run(text, look=''):
    return f'<w:r>{f"<w:rPr>{look}</w:rPr>" if look else ""}<w:t xml:space="preserve">{text}</w:t></w:r>'


def mark(kind):
    return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'


def command(text):
    return f'<w:r><w:instrText xml:space="preserve"> {text} </w:instrText></w:r>'


def field(text, result):
    return [mark('begin'), command(text), mark('separate'), result, mark('end')]


def picture():
    data = io.BytesIO()
    Image.new('RGB', (200, 60), 'navy').save(data, 'PNG')
    data.seek(0)
    return data


def word_file(path, changes=True):
    doc = Document()
    section = doc.sections[0]
    head = section.header.paragraphs[0]
    head.add_run('Umowa najmu — ')
    head.add_run('wersja robocza').italic = True
    add(add(section.footer.paragraphs[0], run('Strona ')), '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>', run(' z dokumentu'))
    entry = lambda place, title, page: (
        f'<w:hyperlink w:anchor="{place}"><w:r><w:t>{title}</w:t></w:r><w:r><w:tab/></w:r>{mark("begin")}{command(f"PAGEREF {place}")}{mark("separate")}'
        f'<w:r><w:t>{page}</w:t></w:r>{mark("end")}</w:hyperlink>')
    add(doc.add_paragraph(), mark('begin'), command('TOC \\o "1-3" \\h'), mark('separate'), entry('_Toc1', 'Postanowienia ogólne', 1))
    add(doc.add_paragraph(), entry('_Toc2', 'Opłaty', 1), mark('end'))
    title = doc.add_heading('Postanowienia ogólne', 1)
    title._p.insert(1, raw('<w:bookmarkStart w:id="7" w:name="_Toc1"/>'))
    add(title, '<w:bookmarkEnd w:id="7"/>')
    lease = doc.add_paragraph('Najemca zapłaci ')
    lease.add_run('1 250,50 zł').bold = True
    lease.add_run(' do dnia ')
    date = lease.add_run('10 stycznia')
    date.italic, date.font.color.rgb = True, RGBColor(200, 0, 0)
    lease.add_run(' na kon')
    lease.add_run('to wynajmującego')
    lease.add_run(', zgodnie z ')
    link = doc.part.relate_to('https://example.com/regulamin?a=1&b=2', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink', is_external=True)
    blue = '<w:color w:val="0000FF"/><w:u w:val="single"/>'
    add(lease, f'<w:hyperlink r:id="{link}">{run("regulaminem ", blue)}{run("budynku", f"<w:b/>{blue}")}</w:hyperlink>',
        '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteReference w:id="2"/></w:r>')
    lease.add_run('. Powierzchnia: 45 m')
    lease.add_run('2').font.superscript = True
    lease.add_run('.')
    second = doc.add_heading('Opłaty', 1)
    second._p.insert(1, raw('<w:bookmarkStart w:id="8" w:name="_Toc2"/>'))
    add(second, '<w:bookmarkEnd w:id="8"/>')
    add(doc.add_paragraph('Wzór na odsetki: '), '<m:oMath><m:r><m:t>o=k·r·t</m:t></m:r></m:oMath>', run(' gdzie k to kwota.'))
    fee = doc.add_paragraph('Opłata ')
    if changes:
        add(fee, '<w:del w:id="21" w:author="A" w:date="2026-01-01T00:00:00Z"><w:r><w:delText xml:space="preserve">stara </w:delText></w:r></w:del>',
            '<w:ins w:id="22" w:author="A" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">nowa </w:t></w:r></w:ins>')
    fee.add_run('obowiązuje od lutego.')
    for text in ('Pierwszy obowiązek najemcy', 'Drugi obowiązek najemcy'):
        doc.add_paragraph(text, style='List Number')
    table = doc.add_table(rows=2, cols=2, style='Table Grid')
    table.cell(0, 0).paragraphs[0].add_run('Pozycja').bold = True
    table.cell(0, 1).paragraphs[0].add_run('Kwota').bold = True
    rent = table.cell(1, 0).paragraphs[0]
    rent.add_run('Czynsz ')
    rent.add_run('podstawowy').font.highlight_color = WD_COLOR_INDEX.YELLOW
    table.cell(1, 1).text = '1 250,50'
    caption = add(doc.add_paragraph(), '<w:bookmarkStart w:id="9" w:name="_Ref55"/>', run('Rysunek '), *field('SEQ Rysunek', run('1')), '<w:bookmarkEnd w:id="9"/>', run(' plan mieszkania '))
    caption.add_run().add_picture(picture())
    add(doc.add_paragraph('Plan pokazuje '), *field('REF _Ref55 \\h', run('Rysunek 1')), run(', a szczegóły '), *field('HYPERLINK "https://example.com/plan"', run('są tutaj', blue)), run('.'))
    add(doc.add_paragraph('Podpis: '), '<w:sdt><w:sdtPr><w:alias w:val="Imię"/></w:sdtPr><w:sdtContent><w:r><w:t>wpisz imię</w:t></w:r></w:sdtContent></w:sdt>', run(' na końcu'))
    add(doc.add_paragraph(), BOX)
    doc.add_comment(lease.runs[1], text='Proszę sprawdzić kwotę', author='A')
    draft = io.BytesIO()
    doc.save(draft)
    with zipfile.ZipFile(draft) as source, zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as made:
        for name in source.namelist():
            data = source.read(name)
            if name == '[Content_Types].xml':
                data = data.replace(b'</Types>', b'<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/></Types>')
            if name == 'word/_rels/document.xml.rels':
                data = data.replace(b'</Relationships>', b'<Relationship Id="rIdFn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/></Relationships>')
            made.writestr(name, data)
        made.writestr('word/footnotes.xml', FOOTNOTES)
    return path


def book_file(path, **more):
    package = '''<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="i">1</dc:identifier><dc:title>Książka</dc:title><dc:language>pl</dc:language></metadata><manifest><item id="a" href="text/a%201.xhtml" media-type="application/xhtml+xml"/>
<item id="n" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="t" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="t"><itemref idref="a"/></spine></package>'''
    page = '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="pl"><head><title>R</title></head><body>{}</body></html>'
    files = {
        'META-INF/container.xml': '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        'OPS/book.opf': package, 'OPS/text/a 1.xhtml': page.format('<h1 id="r">Rozdział pierwszy</h1><p>Był <i>sobie</i> król<br/>i królowa &amp; zamek.</p>'),
        'OPS/nav.xhtml': page.format('<nav><ol><li><a href="text/a%201.xhtml#r">Rozdział pierwszy</a></li></ol></nav>'),
        'OPS/toc.ncx': '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap><navPoint id="p"><navLabel><text>Rozdział pierwszy</text></navLabel><content src="text/a%201.xhtml#r"/></navPoint></navMap></ncx>',
        **more,
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as made:
        made.writestr('mimetype', 'application/epub+zip', zipfile.ZIP_STORED)
        for name, data in files.items():
            made.writestr(name, data)
    return Path(path).read_bytes()


def slides_file(path):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Cm(33.867), Cm(19.05)
    first = deck.slides.add_slide(deck.slide_layouts[1])
    first.shapes.title.text = 'Umowa najmu lokalu na rok 2026'
    body = first.placeholders[1].text_frame
    line = body.paragraphs[0]
    line.add_run().text = 'Najemca płaci '
    amount = line.add_run()
    amount.text, amount.font.bold = '1 250,50 zł', True
    line.add_run().text = ' zgodnie z '
    link = line.add_run()
    link.text, link.hyperlink.address = 'regulaminem budynku', 'https://example.com/regulamin'
    line.add_run().text = ' do 10 stycznia.'
    for number in range(6):
        more = body.add_paragraph()
        more.text, more.level = f'Punkt {number + 1}: wynajmujący oddaje lokal w dobrym stanie i odpowiada za instalacje', number % 2
    first.notes_slide.notes_text_frame.text = 'Przypomnij o kaucji'
    second = deck.slides.add_slide(deck.slide_layouts[5])
    second.shapes.title.text = 'Koszty i opłaty'
    table = second.shapes.add_table(5, 3, Cm(1.5), Cm(5), Cm(20), Cm(6)).table
    for row in range(5):
        for column, text in enumerate(('Pozycja', 'Kwota', 'Uwagi do pozycji') if not row else (f'Czynsz podstawowy {row}', f'{row}00 zł', 'Płatne z góry co miesiąc')):
            table.cell(row, column).text = text
    chart = CategoryChartData()
    chart.categories = ['Styczeń', 'Luty']
    chart.add_series('Opłaty', (120, 150))
    drawn = second.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Cm(22.5), Cm(5), Cm(10), Cm(8), chart).chart
    drawn.has_title = True
    drawn.chart_title.text_frame.text = 'Opłaty miesięczne'
    box = second.shapes.add_textbox(Cm(1.5), Cm(15), Cm(9), Cm(1.6)).text_frame
    box.word_wrap, box.auto_size = True, MSO_AUTO_SIZE.NONE
    box.text = 'Mała ramka z tekstem, który ledwo się mieści w środku'
    box.paragraphs[0].runs[0].font.size = Pt(18)
    third = deck.slides.add_slide(deck.slide_layouts[6])
    group = third.shapes.add_group_shape()
    shape = group.shapes.add_shape(1, Cm(3), Cm(3), Cm(8), Cm(3))
    shape.text_frame.text = 'Tekst w grupie\vdruga linia'
    deck.save(path)
    return path


def sheet_file(path):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Koszty'
    sheet['A1'], sheet['A1'].font = 'Zestawienie kosztów najmu', Font(bold=True, size=16)
    sheet.merge_cells('A1:D1')
    for row in (('Pozycja', 'Kwota', 'Zapłacone', 'Uwagi'), ('Czynsz podstawowy', 1250.5, 'Tak', 'Płatne z góry do 10 stycznia'), ('Prąd i gaz', 320, 'Nie', 'Według licznika'), ('Woda', 80, 'Tak', 'Według licznika')):
        sheet.append(row)
    sheet.add_table(Table(displayName='Koszty', ref='A2:D5', tableStyleInfo=TableStyleInfo(name='TableStyleMedium2', showRowStripes=True)))
    sheet['A7'], sheet['B7'] = 'Razem', '=SUM(Koszty[Kwota])'
    sheet['A8'], sheet['B8'] = 'Zapłacone pozycje', '=COUNTIF(C3:C5,"Tak")'
    sheet['A9'] = '="Do zapłaty: "&B7'
    sheet['A10'] = CellRichText('Uwaga: ', TextBlock(InlineFont(b=True), 'nie płać gotówką'), ' w kasie')
    sheet['A11'], sheet['A11'].alignment = 'Pierwsza linia\nDruga linia', Alignment(wrap_text=True)
    sheet['A12'], sheet['A12'].font, sheet['A12'].fill = 'Biały napis', Font(color='FFFFFFFF'), PatternFill('solid', fgColor='FF203060')
    sheet['B3'].comment = Comment('Sprawdź kwotę w umowie', 'Biuro')
    choice = DataValidation(type='list', formula1='"Tak,Nie"')
    sheet.add_data_validation(choice)
    choice.add('C3:C5')
    for column, width in zip('ABCD', (22, 12, 12, 24)):
        sheet.column_dimensions[column].width = width
    sheet.oddHeader.center.text = 'Biuro rachunkowe &P'
    chart = BarChart()
    chart.title = 'Koszty w miesiącu'
    chart.add_data(Reference(sheet, min_col=2, min_row=2, max_row=5), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=1, min_row=3, max_row=5))
    sheet.add_chart(chart, 'A15')
    other = book.create_sheet('Słownik')
    other.append(('Czynsz podstawowy', 'Opłata za lokal'))
    other.append(('=VLOOKUP("Woda",Koszty!A3:D5,4,FALSE)',))
    book.save(path)
    return path


def with_shared_strings(source, target):
    names = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    strings, seen = etree.Element(f'{names}sst', nsmap={None: names[1:-1]}), {}
    with zipfile.ZipFile(source) as package, zipfile.ZipFile(target, 'w') as made:
        parts = {name: package.read(name) for name in package.namelist() if name != 'xl/sharedStrings.xml'}
        for name in [name for name in parts if name.startswith('xl/worksheets/sheet')]:
            root = etree.fromstring(parts[name])
            for cell in root.iter(f'{names}c'):
                text = cell.find(f'{names}is')
                if text is None:
                    continue
                key = etree.tostring(text)
                if key not in seen:
                    seen[key] = len(seen)
                    item = etree.SubElement(strings, f'{names}si')
                    item.extend(text)
                    strings.set('uniqueCount', str(len(seen)))
                cell.remove(text)
                cell.set('t', 's')
                etree.SubElement(cell, f'{names}v').text = str(seen[key])
            parts[name] = etree.tostring(root)
        types, rels = '[Content_Types].xml', 'xl/_rels/workbook.xml.rels'
        if b'sharedStrings' not in parts[types]:
            parts[types] = parts[types].replace(b'</Types>', b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
        if b'sharedStrings' not in parts[rels]:
            parts[rels] = parts[rels].replace(b'</Relationships>', b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
        parts['xl/sharedStrings.xml'] = etree.tostring(strings)
        for name, data in parts.items():
            made.writestr(name, data)
    return target
