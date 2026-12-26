import io


def physics_pdf():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_htmlbox((50, 50, 500, 300), (
        '<h3>Mechanika</h3><p>Energia spoczynkowa: E = mc<sup>2</sup>, gdzie m to masa ciała.</p><p>v = s / t</p>'
        '<p>Masa protonu wynosi 1,67·10<sup>-27</sup> kg.</p><p>Entropia to, jak już mówiliśmy, miara nieuporządkowania układu.</p>'
        '<p>Następne zajęcia prowadzi doktor Nowak.</p>'))
    page.insert_text((60, 420), 'x =', fontsize=12)
    page.insert_text((90, 412), 'a + b', fontsize=12)
    page.draw_line((86, 417), (122, 417), width=0.6)
    page.insert_text((100, 430), '2', fontsize=12)
    page.insert_text((60, 480), 'Podkreslony tytul', fontsize=12)
    page.draw_line((60, 483), (160, 483), width=0.6)
    page.insert_text((60, 498), 'Dalszy tekst akapitu jest duzo szerszy niz tytul nad nim.', fontsize=12)
    return doc.tobytes()


def physics_docx():
    import docx
    from app.services.formulas import omml, parse
    document, target = docx.Document(), io.BytesIO()
    document.add_paragraph('Objętość kuli: V = 4/3 πr').add_run('3').font.superscript = True
    document.add_paragraph('Odchylenie: ')._p.append(omml(parse(r'\sigma=\sqrt{\frac{\sum (x_i-\mu)^2}{N}}')))
    document.save(target)
    return target.getvalue()
