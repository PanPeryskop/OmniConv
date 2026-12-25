from datetime import date
from decimal import Decimal

from .model import CENT

CHECKED_ON = date(2026, 12, 25)
LANGUAGES = ('en', 'pl', 'de', 'es')


def table(**rows):
    return {language: {key: texts[index] for key, texts in rows.items()} for index, language in enumerate(LANGUAGES)}


TEXTS = table(
    invoice=('Invoice', 'Faktura', 'Rechnung', 'Factura'),
    kind_VAT=('Invoice', 'Faktura', 'Rechnung', 'Factura'),
    kind_KOR=('Corrective invoice', 'Faktura korygująca', 'Korrekturrechnung', 'Factura rectificativa'),
    kind_ZAL=('Advance invoice', 'Faktura zaliczkowa', 'Anzahlungsrechnung', 'Factura de anticipo'),
    kind_ROZ=('Final invoice after advances', 'Faktura rozliczająca zaliczki', 'Schlussrechnung nach Anzahlungen', 'Factura final tras anticipos'),
    kind_UPR=('Simplified invoice', 'Faktura uproszczona', 'Vereinfachte Rechnung', 'Factura simplificada'),
    kind_KOR_ZAL=('Correction of an advance invoice', 'Korekta faktury zaliczkowej', 'Korrektur einer Anzahlungsrechnung', 'Rectificación de una factura de anticipo'),
    kind_KOR_ROZ=('Correction of a final invoice', 'Korekta faktury rozliczającej', 'Korrektur einer Schlussrechnung', 'Rectificación de una factura final'),
    issued=('Date of issue', 'Data wystawienia', 'Ausstellungsdatum', 'Fecha de emisión'),
    place=('Place of issue', 'Miejsce wystawienia', 'Ausstellungsort', 'Lugar de emisión'),
    sold=('Date of sale', 'Data sprzedaży', 'Verkaufsdatum', 'Fecha de venta'),
    period=('Period', 'Okres', 'Zeitraum', 'Período'),
    ksef=('KSeF number', 'Numer KSeF', 'KSeF-Nummer', 'Número KSeF'),
    schema=('Form of the file', 'Wzór pliku', 'Dateimuster', 'Modelo del archivo'),
    seller=('Seller', 'Sprzedawca', 'Verkäufer', 'Vendedor'),
    buyer=('Buyer', 'Nabywca', 'Käufer', 'Comprador'),
    other=('Other party', 'Inny podmiot', 'Weitere Partei', 'Otra parte'),
    role_1=('Factor', 'Faktor', 'Factor', 'Factor'),
    role_2=('Recipient', 'Odbiorca', 'Empfänger', 'Destinatario'),
    role_3=('Original party', 'Podmiot pierwotny', 'Ursprüngliche Partei', 'Parte original'),
    role_4=('Additional buyer', 'Dodatkowy nabywca', 'Weiterer Käufer', 'Comprador adicional'),
    role_5=('Issuer', 'Wystawca faktury', 'Rechnungsaussteller', 'Emisor'),
    role_6=('Payer', 'Dokonujący płatności', 'Zahler', 'Pagador'),
    role_7=('Local government unit, issuer', 'Jednostka samorządu, wystawca', 'Kommunale Einheit, Aussteller', 'Entidad local, emisor'),
    role_8=('Local government unit, recipient', 'Jednostka samorządu, odbiorca', 'Kommunale Einheit, Empfänger', 'Entidad local, destinatario'),
    role_9=('VAT group member, issuer', 'Członek grupy VAT, wystawca', 'Mitglied der MwSt.-Gruppe, Aussteller', 'Miembro del grupo de IVA, emisor'),
    role_10=('VAT group member, recipient', 'Członek grupy VAT, odbiorca', 'Mitglied der MwSt.-Gruppe, Empfänger', 'Miembro del grupo de IVA, destinatario'),
    role_11=('Employee', 'Pracownik', 'Mitarbeiter', 'Empleado'),
    nip=('Tax number (NIP)', 'NIP', 'Steuernummer (NIP)', 'Número fiscal (NIP)'),
    tax_id=('Tax number', 'Numer podatkowy', 'Steuernummer', 'Número fiscal'),
    lines=('Items', 'Pozycje', 'Positionen', 'Conceptos'),
    order=('Order', 'Zamówienie', 'Bestellung', 'Pedido'),
    order_total=('Value of the order with VAT', 'Wartość zamówienia z VAT', 'Bestellwert mit MwSt.', 'Valor del pedido con IVA'),
    no=('No.', 'Lp.', 'Nr.', 'N.º'),
    name=('Name', 'Nazwa', 'Bezeichnung', 'Nombre'),
    quantity=('Quantity', 'Ilość', 'Menge', 'Cantidad'),
    unit=('Unit', 'Jednostka', 'Einheit', 'Unidad'),
    price=('Price', 'Cena', 'Preis', 'Precio'),
    price_net=('Net price', 'Cena netto', 'Nettopreis', 'Precio neto'),
    price_gross=('Gross price', 'Cena brutto', 'Bruttopreis', 'Precio bruto'),
    discount=('Discount', 'Rabat', 'Rabatt', 'Descuento'),
    net=('Net', 'Netto', 'Netto', 'Neto'),
    vat=('VAT', 'VAT', 'MwSt.', 'IVA'),
    gross=('Gross', 'Brutto', 'Brutto', 'Bruto'),
    rate=('VAT rate', 'Stawka VAT', 'MwSt.-Satz', 'Tipo de IVA'),
    vat_pln=('VAT in PLN', 'VAT w PLN', 'MwSt. in PLN', 'IVA en PLN'),
    before=('before the correction', 'przed korektą', 'vor der Korrektur', 'antes de la corrección'),
    summary=('Summary by VAT rate', 'Podsumowanie według stawek VAT', 'Übersicht nach MwSt.-Satz', 'Resumen por tipo de IVA'),
    together=('Total', 'Razem', 'Summe', 'Total'),
    total=('Total amount', 'Kwota należności', 'Gesamtbetrag', 'Importe total'),
    to_pay=('To pay', 'Do zapłaty', 'Zu zahlen', 'A pagar'),
    left=('Left to pay', 'Pozostało do zapłaty', 'Noch zu zahlen', 'Queda por pagar'),
    overpaid=('Overpaid, to settle', 'Nadpłata do rozliczenia', 'Überzahlt, zu verrechnen', 'Pagado de más, a liquidar'),
    exchange=('Exchange rate', 'Kurs waluty', 'Wechselkurs', 'Tipo de cambio'),
    payment=('Payment', 'Płatność', 'Zahlung', 'Pago'),
    due=('Payment deadline', 'Termin płatności', 'Zahlungsfrist', 'Fecha límite de pago'),
    method=('Method', 'Forma płatności', 'Zahlungsart', 'Forma de pago'),
    method_1=('Cash', 'Gotówka', 'Bar', 'Efectivo'),
    method_2=('Card', 'Karta', 'Karte', 'Tarjeta'),
    method_3=('Voucher', 'Bon', 'Gutschein', 'Vale'),
    method_4=('Cheque', 'Czek', 'Scheck', 'Cheque'),
    method_5=('Credit', 'Kredyt', 'Kredit', 'Crédito'),
    method_6=('Transfer', 'Przelew', 'Überweisung', 'Transferencia'),
    method_7=('Mobile payment', 'Płatność mobilna', 'Mobile Zahlung', 'Pago móvil'),
    paid=('Paid', 'Zapłacono', 'Bezahlt', 'Pagado'),
    paid_part=('Part paid', 'Zapłacono część', 'Teilweise bezahlt', 'Pagado en parte'),
    yes=('yes', 'tak', 'ja', 'sí'),
    account=('Account number', 'Numer konta', 'Kontonummer', 'Número de cuenta'),
    account_factor=('Factor\'s account', 'Konto faktora', 'Konto des Factors', 'Cuenta del factor'),
    corrected=('Corrects the invoice', 'Dotyczy faktury', 'Korrigiert die Rechnung', 'Rectifica la factura'),
    reason=('Reason for the correction', 'Przyczyna korekty', 'Grund der Korrektur', 'Motivo de la rectificación'),
    advances=('Advance invoices', 'Faktury zaliczkowe', 'Anzahlungsrechnungen', 'Facturas de anticipo'),
    charges=('Charges and deductions', 'Obciążenia i odliczenia', 'Zuschläge und Abzüge', 'Cargos y deducciones'),
    marks=('Remarks', 'Adnotacje', 'Vermerke', 'Anotaciones'),
    mark_P_16=('cash method', 'metoda kasowa', 'Ist-Versteuerung (metoda kasowa)', 'método de caja'),
    mark_P_17=('self-billing', 'samofakturowanie', 'Gutschrift (Selbstfakturierung)', 'autofacturación'),
    mark_P_18=('reverse charge', 'odwrotne obciążenie', 'Steuerschuldnerschaft des Leistungsempfängers', 'inversión del sujeto pasivo'),
    mark_P_18A=('split payment mechanism', 'mechanizm podzielonej płatności', 'Split-Payment-Verfahren', 'mecanismo de pago dividido'),
    mark_P_19=('VAT exemption', 'zwolnienie z VAT', 'MwSt.-Befreiung', 'exención de IVA'),
    mark_P_23=('simplified triangular procedure', 'procedura trójstronna uproszczona', 'vereinfachtes Dreiecksgeschäft', 'operación triangular simplificada'),
    mark_P_PMarzy=('margin scheme', 'procedura marży', 'Differenzbesteuerung', 'régimen de margen'),
    notes=('Additional information', 'Dodatkowe informacje', 'Weitere Angaben', 'Información adicional'),
    extra=('Other data from the file', 'Pozostałe dane z pliku', 'Weitere Daten aus der Datei', 'Otros datos del archivo'),
    extra_more=('and {count} more values', 'i jeszcze {count} wartości', 'und {count} weitere Werte', 'y {count} valores más'),
    not_proof=('This view was made from a file. It does not prove that the invoice is in KSeF.', 'Ten podgląd powstał z pliku. Nie potwierdza, że faktura jest w KSeF.', 'Diese Ansicht stammt aus einer Datei. Sie beweist nicht, dass die Rechnung in KSeF ist.', 'Esta vista se hizo a partir de un archivo. No prueba que la factura esté en KSeF.'),
    rate_1=('23% or 22%', '23% lub 22%', '23 % oder 22 %', '23 % o 22 %'),
    rate_2=('8% or 7%', '8% lub 7%', '8 % oder 7 %', '8 % o 7 %'),
    rate_3=('5%', '5%', '5 %', '5 %'),
    rate_4=('taxi flat rate', 'ryczałt taksówek', 'Taxi-Pauschale', 'tarifa fija de taxi'),
    rate_5=('OSS procedure', 'procedura OSS', 'OSS-Verfahren', 'régimen OSS'),
    rate_6=('0%', '0%', '0 %', '0 %'),
    rate_6_1=('0% in the country', '0% w kraju', '0 % im Inland', '0 % en el país'),
    rate_6_2=('0% intra-EU supply', '0% dostawa do UE', '0 % innergemeinschaftliche Lieferung', '0 % entrega intracomunitaria'),
    rate_6_3=('0% export', '0% eksport', '0 % Export', '0 % exportación'),
    rate_7=('exempt', 'zwolnione', 'befreit', 'exento'),
    rate_8=('outside the country', 'poza krajem', 'außerhalb des Landes', 'fuera del país'),
    rate_9=('services for the EU, art. 100', 'usługi dla UE, art. 100', 'Leistungen in die EU, Art. 100', 'servicios a la UE, art. 100'),
    rate_10=('reverse charge', 'odwrotne obciążenie', 'Reverse Charge', 'inversión del sujeto pasivo'),
    rate_11=('margin', 'marża', 'Differenzbesteuerung', 'margen'),
    x_NrKlienta=('Customer number', 'Numer klienta', 'Kundennummer', 'Número de cliente'),
    x_KRS=('KRS', 'KRS', 'KRS', 'KRS'),
    x_REGON=('REGON', 'REGON', 'REGON', 'REGON'),
    x_BDO=('BDO', 'BDO', 'BDO', 'BDO'),
    x_WZ=('Delivery note (WZ)', 'Dokument WZ', 'Lieferschein (WZ)', 'Albarán (WZ)'),
    x_P_15ZK=('Amount before the correction', 'Kwota przed korektą', 'Betrag vor der Korrektur', 'Importe antes de la corrección'),
    x_NrZamowienia=('Order number', 'Numer zamówienia', 'Bestellnummer', 'Número de pedido'),
    x_DataZamowienia=('Order date', 'Data zamówienia', 'Bestelldatum', 'Fecha del pedido'),
    x_NrUmowy=('Contract number', 'Numer umowy', 'Vertragsnummer', 'Número de contrato'),
    x_DataUmowy=('Contract date', 'Data umowy', 'Vertragsdatum', 'Fecha del contrato'),
    x_KursWaluty=('Exchange rate for an item', 'Kurs waluty dla pozycji', 'Wechselkurs der Position', 'Tipo de cambio del concepto'),
    x_P_6A=('Date of sale of an item', 'Data sprzedaży pozycji', 'Verkaufsdatum der Position', 'Fecha de venta del concepto'),
    x_WarunkiSkonta=('Discount for early payment', 'Skonto', 'Skonto', 'Descuento por pronto pago'),
    x_WysokoscSkonta=('Amount of the early discount', 'Wysokość skonta', 'Höhe des Skontos', 'Importe del descuento'),
    file=('File', 'Plik', 'Datei', 'Archivo'),
    kind=('Kind', 'Rodzaj', 'Art', 'Tipo'),
    currency=('Currency', 'Waluta', 'Währung', 'Moneda'),
    look=('Check', 'Sprawdź', 'Prüfen', 'Comprobar'),
    number=('Number', 'Numer', 'Nummer', 'Número'),
    invoices=('Invoices', 'Faktury', 'Rechnungen', 'Facturas'),
    codes=('Codes', 'Kody', 'Codes', 'Códigos'),
    source=('Read from', 'Odczytano z', 'Gelesen aus', 'Leído de'),
    source_xml=('KSeF file', 'pliku KSeF', 'KSeF-Datei', 'archivo KSeF'),
    source_text=('text of the document', 'tekstu dokumentu', 'Dokumenttext', 'texto del documento'),
    source_scan=('scan or photo', 'skanu lub zdjęcia', 'Scan oder Foto', 'escaneo o foto'),
)
PROBLEMS = table(
    seller_nip_wrong=('The seller\'s tax number {nip} has a wrong check digit.', 'NIP sprzedawcy {nip} ma złą cyfrę kontrolną.', 'Die Steuernummer des Verkäufers {nip} hat eine falsche Prüfziffer.', 'El NIP del vendedor {nip} tiene un dígito de control incorrecto.'),
    buyer_nip_wrong=('The buyer\'s tax number {nip} has a wrong check digit.', 'NIP nabywcy {nip} ma złą cyfrę kontrolną.', 'Die Steuernummer des Käufers {nip} hat eine falsche Prüfziffer.', 'El NIP del comprador {nip} tiene un dígito de control incorrecto.'),
    account_wrong=('The account number {account} has a wrong check sum. A digit may be missing or changed.', 'Numer konta {account} ma złą sumę kontrolną. Może brakować cyfry albo jest pomyłka.', 'Die Kontonummer {account} hat eine falsche Prüfsumme. Vielleicht fehlt eine Ziffer.', 'El número de cuenta {account} tiene una suma de control incorrecta. Puede faltar un dígito.'),
    line_value=('Item {line}: quantity times price gives {expected}, but the file says {found}.', 'Pozycja {line}: ilość razy cena daje {expected}, a w pliku jest {found}.', 'Position {line}: Menge mal Preis ergibt {expected}, in der Datei steht {found}.', 'Concepto {line}: cantidad por precio da {expected}, pero el archivo dice {found}.'),
    rate_unknown=('Item {line}: the VAT rate "{rate}" is not on the list of this form.', 'Pozycja {line}: stawki VAT „{rate}” nie ma na liście tego wzoru.', 'Position {line}: Der MwSt.-Satz „{rate}“ steht nicht auf der Liste dieses Musters.', 'Concepto {line}: el tipo de IVA «{rate}» no está en la lista de este modelo.'),
    lines_sum=('Rate {rate}: the items add up to {expected}, but the summary says {found}.', 'Stawka {rate}: suma pozycji to {expected}, a w podsumowaniu jest {found}.', 'Satz {rate}: Die Positionen ergeben {expected}, in der Übersicht steht {found}.', 'Tipo {rate}: los conceptos suman {expected}, pero el resumen dice {found}.'),
    vat_value=('Rate {rate}: VAT should be about {expected}, but the file says {found}.', 'Stawka {rate}: VAT powinien wynosić około {expected}, a w pliku jest {found}.', 'Satz {rate}: Die MwSt. sollte etwa {expected} sein, in der Datei steht {found}.', 'Tipo {rate}: el IVA debería ser unos {expected}, pero el archivo dice {found}.'),
    total_sum=('Net plus VAT gives {expected}, but the total is {found}.', 'Netto plus VAT daje {expected}, a kwota należności to {found}.', 'Netto plus MwSt. ergibt {expected}, der Gesamtbetrag ist {found}.', 'Neto más IVA da {expected}, pero el total es {found}.'),
    due_early=('The payment deadline {due} is before the date of issue {issued}.', 'Termin płatności {due} jest przed datą wystawienia {issued}.', 'Die Zahlungsfrist {due} liegt vor dem Ausstellungsdatum {issued}.', 'La fecha límite {due} es anterior a la fecha de emisión {issued}.'),
    issued_later=('The date of issue {issued} is in the future.', 'Data wystawienia {issued} jest w przyszłości.', 'Das Ausstellungsdatum {issued} liegt in der Zukunft.', 'La fecha de emisión {issued} está en el futuro.'),
    schema_unknown=('The app does not know the form "{schema}". It shows only the fields it recognises. The rest is under "Other data from the file".', 'Aplikacja nie zna wzoru „{schema}”. Pokazuje tylko pola, które rozpoznała. Reszta jest w „Pozostałe dane z pliku”.', 'Die App kennt das Muster „{schema}“ nicht. Sie zeigt nur erkannte Felder. Der Rest steht unter „Weitere Daten aus der Datei“.', 'La aplicación no conoce el modelo «{schema}». Muestra solo los campos que reconoce. El resto está en «Otros datos del archivo».'),
    value_unread=('The field {name} has the value "{text}", which cannot be read.', 'Pole {name} ma wartość „{text}”, której nie da się odczytać.', 'Das Feld {name} hat den Wert „{text}“, der nicht lesbar ist.', 'El campo {name} tiene el valor «{text}», que no se puede leer.'),
    fields_missing=('Not found in the file: {fields}. Fill it in yourself.', 'Nie znaleziono w pliku: {fields}. Uzupełnij to ręcznie.', 'Nicht in der Datei gefunden: {fields}. Bitte selbst ergänzen.', 'No se encontró en el archivo: {fields}. Complétalo tú.'),
    fields_unsure=('Compare the marked fields with the document.', 'Porównaj zaznaczone pola z dokumentem.', 'Vergleiche die markierten Felder mit dem Dokument.', 'Compara los campos marcados con el documento.'),
    read_from_scan=('Read from a picture. Digits can be misread.', 'Odczytano z obrazu. Cyfry mogą być przekręcone.', 'Aus einem Bild gelesen. Ziffern können falsch erkannt sein.', 'Leído de una imagen. Puede haber dígitos mal leídos.'),
    hidden_text=('The file has text that people cannot see. It was left out. Look at this invoice carefully.', 'W pliku jest tekst, którego nie widać. Został pominięty. Przyjrzyj się tej fakturze.', 'Die Datei enthält unsichtbaren Text. Er wurde weggelassen. Sieh dir diese Rechnung genau an.', 'El archivo tiene texto que no se ve. Se ha omitido. Revisa bien esta factura.'),
    command_text=('The file has a sentence that tells a program what to do. It was left out. Look at this invoice carefully.', 'W pliku jest zdanie z poleceniem dla programu. Zostało pominięte. Przyjrzyj się tej fakturze.', 'Die Datei enthält einen Satz mit Anweisungen an ein Programm. Er wurde weggelassen. Sieh dir diese Rechnung genau an.', 'El archivo tiene una frase con órdenes para un programa. Se ha omitido. Revisa bien esta factura.'),
    factor=('The invoice asks to pay another company (a factor). Make sure that you know about it.', 'Faktura każe zapłacić innej firmie (faktorowi). Upewnij się, że o tym wiesz.', 'Laut Rechnung ist an eine andere Firma (Factor) zu zahlen. Vergewissere dich, dass du davon weißt.', 'La factura pide pagar a otra empresa (un factor). Asegúrate de que lo sabes.'),
    repeated=('The same invoice is in the file {file}. Do not pay twice.', 'Ta sama faktura jest w pliku {file}. Nie płać dwa razy.', 'Dieselbe Rechnung ist in der Datei {file}. Nicht doppelt bezahlen.', 'La misma factura está en el archivo {file}. No pagues dos veces.'),
    repeated_saved=('An invoice with this number from this company is already in your history.', 'Faktura tej firmy o tym numerze jest już w Twojej historii.', 'Eine Rechnung dieser Firma mit dieser Nummer steht schon in deinem Verlauf.', 'Una factura de esta empresa con este número ya está en tu historial.'),
    other_account=('Earlier invoices of this company in your history: {count}. They had another account. Call the company on a number you already know, not the one from this invoice.', 'Poprzednie faktury tej firmy w Twojej historii: {count}. Miały inne konto. Zadzwoń do firmy pod numer, który znasz, a nie ten z faktury.', 'Frühere Rechnungen dieser Firma in deinem Verlauf: {count}. Sie hatten ein anderes Konto. Ruf die Firma unter einer Nummer an, die du schon kennst, nicht unter der auf der Rechnung.', 'Facturas anteriores de esta empresa en tu historial: {count}. Tenían otra cuenta. Llama a la empresa a un número que ya conozcas, no al de la factura.'),
    other_account_far=('Earlier invoices of this company had another account. Call the company on a number you already know, not the one from this invoice.', 'Poprzednie faktury tej firmy miały inne konto. Zadzwoń do firmy pod numer, który znasz, a nie ten z faktury.', 'Frühere Rechnungen dieser Firma hatten ein anderes Konto. Ruf die Firma unter einer Nummer an, die du schon kennst, nicht unter der auf der Rechnung.', 'Las facturas anteriores de esta empresa tenían otra cuenta. Llama a la empresa a un número que ya conozcas, no al de la factura.'),
)


def language_of(value):
    return value if value in LANGUAGES else 'en'


def text(language, key, **values):
    return TEXTS[language][key].format(**values) if key in TEXTS[language] else ''


def money(value, language):
    if value is None:
        return ''
    whole = value.quantize(CENT) if value == value.quantize(CENT) else value.normalize()
    return number(whole, language)


def number(value, language):
    if value is None:
        return ''
    shown = f'{value:,f}'
    if '.' in shown and value == value.to_integral_value() and value.as_tuple().exponent < -2:
        shown = shown.partition('.')[0]
    marks = {'pl': '\u00a0,', 'de': '.,', 'es': '.,'}.get(language, ',.')
    return shown.translate(str.maketrans({',': marks[0], '.': marks[1]}))


def quantity(value, language):
    if value is None:
        return ''
    whole = value.to_integral_value()
    return number(whole if value == whole else value.normalize(), language)


def day(value, language):
    if not isinstance(value, date):
        return ''
    return value.strftime({'pl': '%d.%m.%Y', 'de': '%d.%m.%Y', 'es': '%d/%m/%Y'}.get(language, '%Y-%m-%d'))


def rate(bucket, language):
    return text(language, f'rate_{bucket}') or bucket


FIELD_NAMES = {'number': 'number', 'seller_nip': 'nip', 'issued': 'issued', 'total': 'total', 'currency': 'currency'}


def shown(key, value, language):
    if isinstance(value, Decimal):
        return money(value, language)
    if isinstance(value, date):
        return day(value, language)
    if key == 'fields':
        return ', '.join(text(language, FIELD_NAMES.get(name, name)).lower() if name not in ('seller_nip',) else text(language, 'nip') for name in value)
    if key == 'rate' and f'rate_{value}' in TEXTS[language]:
        return rate(value, language)
    return str(value)


def problem_text(found, language):
    return PROBLEMS[language][found['code']].format(**{key: shown(key, value, language) for key, value in found['details'].items()})
