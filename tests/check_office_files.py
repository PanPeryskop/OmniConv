import io
import zipfile

from docx import Document
from docx.oxml import parse_xml
from docx.shared import Inches
from pptx import Presentation
from pptx.util import Inches as SlideInches

from tests import check_files as files

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
RELATIONS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
SHEET = 'application/vnd.openxmlformats-officedocument.spreadsheetml'


def cropped(shape):
    shape.crop_left, shape.crop_right = 0.25, 0.1


def word(path, busy=True):
    doc = Document()
    doc.add_paragraph('Umowa z klientem.')
    if busy:
        doc.core_properties.author, doc.core_properties.comments = 'Jan Kowalski', ''
        price = doc.add_paragraph('Cena wynosi ')
        price._p.append(parse_xml(f'<w:del {W} w:id="1" w:author="Anna Recenzentka"><w:r><w:delText>skreslonacena</w:delText></w:r></w:del>'))
        price._p.append(parse_xml(f'<w:ins {W} w:id="2" w:author="Anna Recenzentka"><w:r><w:t>1200 zl</w:t></w:r></w:ins>'))
        line = doc.add_paragraph('Jawny poczatek ')
        run = line.add_run('ukrytamarza')
        run.font.hidden = True
        line.add_run(' jawny koniec.')
        doc.add_comment(line.runs[0], 'komentarzwewnetrzny', author='Anna Recenzentka', initials='AR')
        style = doc.styles.add_style('Schowany', 1)
        style.font.hidden = True
        doc.add_paragraph('ukrytystylem', style='Schowany')
        shown = doc.add_paragraph('', style='Schowany').add_run('widoczny mimo stylu')
        shown.font.hidden = False
        picture = doc.add_picture(io.BytesIO(files.jpeg()), width=Inches(2))
        blip = next(picture._inline.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}blip'))
        blip.addnext(parse_xml('<a:srcRect xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" l="25000" r="10000"/>'))
        picture._inline.docPr.set('descr', 'C:\\Users\\jkowalski\\Pictures\\foto.jpg')
    else:
        doc.core_properties.author, doc.core_properties.comments = 'Jan', ''
    doc.add_paragraph('Koniec dokumentu https://example.com/a i http://x.pl/b.')
    doc.save(path)


def slides(path, busy=True):
    deck = Presentation()
    first = deck.slides.add_slide(deck.slide_layouts[1])
    first.shapes.title.text, first.placeholders[1].text = 'Oferta', 'Tresc widoczna'
    if busy:
        first.notes_slide.notes_text_frame.text = 'notatkaprelegenta'
        second = deck.slides.add_slide(deck.slide_layouts[1])
        second.shapes.title.text = 'ukrytyslajd'
        second._element.set('show', '0')
        third = deck.slides.add_slide(deck.slide_layouts[6])
        third.shapes.add_textbox(SlideInches(-5), SlideInches(1), SlideInches(3), SlideInches(1)).text_frame.text = 'pozaslajdem'
        third.shapes.add_textbox(SlideInches(-1), SlideInches(1), SlideInches(3), SlideInches(1)).text_frame.text = 'wystaje troche'
        cropped(third.shapes.add_picture(io.BytesIO(files.jpeg()), SlideInches(2), SlideInches(2), SlideInches(3)))
        first.shapes.title.click_action.target_slide = second
    deck.core_properties.author = 'Jan Kowalski'
    deck.save(path)


def cell(place, value=None, formula='', kind='', more=''):
    tag = f' t="{kind}"' if kind else ''
    return f'<c r="{place}"{tag}>{f"<f{more}>{formula}</f>" if formula or more else ""}{f"<v>{value}</v>" if value is not None else ""}</c>'


STRINGS = ['Nazwa', 'Cena', 'Zakup', 'Towar A', 'Towar B', 'ukrytywiersz', 'marzaukryta', 'produkt &amp; ukryty', 'haslobardzotajne', 'Podsumowanie']
OFFER = (
    f'{HEAD}<worksheet {MAIN}><cols><col min="3" max="3" width="9" hidden="1"/></cols><sheetData>'
    '<row r="1">' + cell('A1', 0, kind='s') + cell('B1', 1, kind='s') + cell('C1', 2, kind='s') + '</row>'
    '<row r="2">' + cell('A2', 3, kind='s') + cell('B2', 100) + cell('C2', 70.5) + cell('D2', 170.5, 'B2+C2', more=' t="shared" ref="D2:D4" si="0"') + '</row>'
    '<row r="3" hidden="1">' + cell('A3', 5, kind='s') + cell('B3', 200) + cell('D3', 200, more=' t="shared" si="0"') + '</row>'
    '<row r="4">' + cell('A4', 4, kind='s') + cell('B4', 300) + cell('D4', 300, more=' t="shared" si="0"') + '</row>'
    '<row r="5">' + cell('A5', 22, "'Marze i koszty'!B2*2") + cell('B5', 700, 'B4+400') + cell('E5', 11, 'Stawka') + cell('F5', 600, 'SUM(B2:B4)') + '</row>'
    '</sheetData><dataValidations count="2"><dataValidation type="list" sqref="G1"><formula1>\'Marze i koszty\'!$A$1:$A$2</formula1></dataValidation>'
    '<dataValidation type="whole" sqref="G2"><formula1>1</formula1></dataValidation></dataValidations><legacyDrawing r:id="rId2"/></worksheet>'
)
COSTS = f'{HEAD}<worksheet {MAIN}><sheetData><row r="1">{cell("A1", 7, kind="s")}{cell("B1", 6, kind="s")}</row><row r="2"><c r="A2" t="inlineStr"><is><t>wpisanytekst</t></is></c>{cell("B2", 11)}</row></sheetData></worksheet>'
VERY = f'{HEAD}<worksheet {MAIN}><sheetData><row r="1">{cell("A1", 8, kind="s")}</row></sheetData></worksheet>'
SUMMARY = f'{HEAD}<worksheet {MAIN}><sheetData><row r="1">{cell("A1", 9, kind="s")}{cell("B1", 100, "Oferta!B2")}</row></sheetData></worksheet>'
VML = '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel"><v:shape id="s1"><x:ClientData ObjectType="Note"><x:Row>1</x:Row></x:ClientData></v:shape></xml>'


def rels(*links):
    return f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + ''.join(
        f'<Relationship Id="rId{number}" Type="{RELATIONS}/{kind}" Target="{target}"{outside}/>' for number, (kind, target, *rest) in enumerate(links, 1) for outside in [' TargetMode="External"' if rest else '']
    ) + '</Relationships>'


def excel_parts():
    sheets = {'Marze i koszty': ('hidden', COSTS), 'Oferta': ('visible', OFFER), 'Tajny': ('veryHidden', VERY), 'Razem': ('visible', SUMMARY)}
    listed = ''.join(f'<sheet name="{name}" sheetId="{number}" state="{state}" r:id="rId{number}"/>' for number, (name, (state, _data)) in enumerate(sheets.items(), 1))
    names = '<definedName name="Lokalna" localSheetId="3">Razem!$A$1</definedName><definedName name="Stawka">\'Marze i koszty\'!$B$2</definedName><definedName name="Zwykla">Oferta!$B$2</definedName>'
    parts = {
        'xl/workbook.xml': f'{HEAD}<workbook {MAIN}><bookViews><workbookView activeTab="1"/></bookViews><sheets>{listed}</sheets><definedNames>{names}</definedNames></workbook>',
        'xl/_rels/workbook.xml.rels': rels(*(('worksheet', f'worksheets/sheet{number}.xml') for number in range(1, 5)), ('sharedStrings', 'sharedStrings.xml'), ('calcChain', 'calcChain.xml')),
        'xl/sharedStrings.xml': f'{HEAD}<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' + ''.join(f'<si><t>{text}</t></si>' for text in STRINGS) + '</sst>',
        'xl/calcChain.xml': f'{HEAD}<calcChain xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><c r="D2" i="2"/></calcChain>',
        'xl/worksheets/_rels/sheet2.xml.rels': rels(('comments', '../comments1.xml'), ('vmlDrawing', '../drawings/vml1.vml')),
        'xl/comments1.xml': f'{HEAD}<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><authors><author>Anna Recenzentka</author></authors><commentList><comment ref="A2" authorId="0"><text><t>notatkaukryta</t></text></comment></commentList></comments>',
        'xl/drawings/vml1.vml': VML,
        'docProps/core.xml': f'{HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Jan Kowalski</dc:creator></cp:coreProperties>',
        '_rels/.rels': rels(('officeDocument', 'xl/workbook.xml'), ('core-properties', 'docProps/core.xml')),
    }
    parts.update({f'xl/worksheets/sheet{number}.xml': data for number, (_state, data) in enumerate(sheets.values(), 1)})
    kinds = {'xl/workbook.xml': f'{SHEET}.sheet.main+xml', 'xl/sharedStrings.xml': f'{SHEET}.sharedStrings+xml', 'xl/calcChain.xml': f'{SHEET}.calcChain+xml', 'xl/comments1.xml': f'{SHEET}.comments+xml', 'docProps/core.xml': 'application/vnd.openxmlformats-package.core-properties+xml'}
    kinds.update({f'xl/worksheets/sheet{number}.xml': f'{SHEET}.worksheet+xml' for number in range(1, 5)})
    return parts, kinds


def zipped(path, parts, kinds):
    types = ''.join(f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in kinds.items() if name in parts)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as package:
        package.writestr('[Content_Types].xml', f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="vml" ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>{types}</Types>')
        for name, data in parts.items():
            package.writestr(name, data)


def excel(path, change=None):
    parts, kinds = excel_parts()
    if change:
        change(parts, kinds)
    zipped(path, parts, kinds)
