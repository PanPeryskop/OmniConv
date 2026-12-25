import re
import unicodedata

from .fields import OWN

ACCOUNT, CONSENT, SIGNATURE = 'account', 'consent', 'signature'
SKIP = 'skip'
PATTERNS = tuple((key, re.compile(pattern)) for key, pattern in (
    (SKIP, r'(?:poprzedni|uzywan)\w* nazwisk\w*|nazwisk\w*(?: \w+)? poprzedni\w*|nazwisko (?:rodowe|panienskie) (?:matki|ojca)|previous (?:sur)?names?|fruhere\w* name\w*'),
    (SKIP, r'(?:nazw\w*|numer|nr) i (?:nr|numer|adres|siedzib\w*)\b.{0,40}|(?:seria|rodzaj|rodzaju)[ ,].{0,60}(?:dokumentu|numer)\w*(?! dowodu)|miejscowosc[ ,]*(?:i|,)? *data|place and date|ort,? datum|lugar y fecha'),
    (SKIP, r'\bwalut\w*|\bkwot\w*|\bcurrency\b|\bamount\b|\bwahrung\b|\bbetrag\b|\bmoneda\b|\bimporte\b|\bswift\b|\bbic\b'),
    (SKIP, r'\b(?:kraj|adres|kod|miejscowosc|nazwa)\w* (?:i adres )?(?:siedziby )?(?:banku|oddzialu|organu|urzedu|platnika|pracodawcy)\b(?<!nazwa banku)'),
    ('surname_name', r'nazwisko (?:i|oraz) imi(?:e|ona)|name, vorname|(?:nach|zu)name (?:und|,) vorname|apellidos y nombres?|surname and (?:first )?name|last name,? first name'),
    ('full_name', r'imi(?:e|ona) \(?(?:i|oraz)?\)? ?nazwisko|full name|(?:first )?name and (?:sur|last )name|first and last name|vor- (?:und|u\.) (?:nach|zu|familien)name|vorname (?:und|,) (?:nach|zu)?name|nombres? y apellidos?'),
    ('father_name', r'imi\w+ ojca|father\W?s (?:first |given )?name|(?:vor)?name des vaters|nombre del padre'),
    ('mother_name', r'imi\w+ matki|mother\W?s (?:first |given )?name|(?:vor)?name der mutter|nombre de la madre'),
    ('maiden_name', r'nazwisko (?:rodowe|panienskie)|maiden name|birth name|name at birth|geburtsname|apellidos? de soltera'),
    ('company_nip', r'nip (?:firmy|spolki)'),
    ('company', r'nazwa (?:pelna|skrocona)|pelna nazwa|nazwa (?:\w+ )?(?:firmy|przedsiebiorcy|przedsiebiorstwa|podmiotu)|\bfirma\b(?! del)|company(?: name)?|firmenname|name der firma|razon social|nombre de la empresa'),
    ('second_name', r'drugie imie|second name|middle name|zweiter vorname|segundo nombre'),
    ('first_name', r'(?:pierwsze )?\bimi(?:e|ona)\b|first name|given names?|\bvornamen?\b|\bnombres?\b(?! (?:de|del)\b)'),
    ('surname', r'\bnazwisko\b|surname|last name|family name|\bnachname\b|familienname|\bapellidos?\b'),
    ('pesel', r'\bpesel\b'),
    ('nip', r'\bnip\b|tax (?:id|number|identification)\w*(?: number)?|steuer(?:identifikations)?-?(?:nummer|id)\b|steuer-id\w*|\bnif\b'),
    ('regon', r'\bregon\b'),
    ('krs', r'\bkrs\b'),
    ('id_card', r'(?:seri\w+ i (?:nr|numer)|nr|numer|numeru) dowodu(?: osobistego)?|dow\w+ osobist\w+|identity card|id card|personalausweis\w*|\bdni\b|documento de identidad'),
    ('passport', r'paszport\w*|passport|reisepass\w*|pasaporte'),
    ('birth_date_place', r'dat\w+ i miejsce urodzenia|date and place of birth|geburtsdatum und -?ort|fecha y lugar de nacimiento'),
    ('birth_date', r'dat\w+ urodzenia|date of birth|birth ?date|geburtsdatum|geboren am|fecha de nacimiento|\bur\. dnia|urodzon\w+ dnia'),
    ('birth_place', r'miejsce urodzenia|place of birth|birth ?place|geburtsort|lugar de nacimiento'),
    ('citizenship', r'obywatelstw\w+|nationality|citizenship|staatsangehorigkeit|nacionalidad'),
    ('email', r'(?:adres(?:u)? )?e-?mail\w*(?:[- ]?adress?e?)?|poczt\w* elektroniczn\w*|correo electronico'),
    ('phone', r'(?:(?:nr|numer) )?telefon\w*(?:nummer)?(?: kontaktow\w+)?|\btel\.|\bkomorkow\w+|phone(?: number)?|mobile|handy(?:nummer)?|\bmovil\b'),
    ('tax_office', r'(?:naczelnik\w* )?urz[ea]d\w* skarbow\w+|tax office|finanzamt|delegacion de hacienda|agencia tributaria'),
    ('bank', r'nazwa banku|bank name|name (?:der|of the) bank|kreditinstitut|nombre del banco'),
    ('iban', r'(?:(?:nr|numer) )?(?:rachun\w+|kont[oa])\b(?: bankow\w+)?(?: iban)?|\biban\b|(?:bank )?account(?: number| no\.?)?|konto(?:nummer|verbindung)|(?:numero de )?cuenta(?: bancaria)?'),
    ('postcode_town', r'kod(?: pocztowy)?(?: i |, ?| )(?:miejscowosc|miasto|poczta)|postcode and (?:town|city)|zip(?: code)? and city|plz,? (?:und )?(?:wohn)?ort|postleitzahl,? (?:und )?(?:wohn)?ort|codigo postal y (?:localidad|ciudad|poblacion)'),
    ('postcode', r'kod pocztowy|^\W*kod\W*$|postal code|post ?code|\bzip(?: code)?\b|postleitzahl|\bplz\b|codigo postal'),
    ('post', r'\bpoczta\b'),
    ('street_house', r'(?:ulica|ul\.)(?:,? (?:i )?|, )(?:nr|numer)(?: domu)?\b(?:[ /,i]+(?:nr |numer )?(?:lokalu|mieszkania))?|street and (?:house )?number|strasse(?: und|,) (?:haus)?(?:nummer|nr)\.?|calle y numero'),
    ('house', r'(?:nr|numer)\.? (?:domu|budynku|posesji)|house (?:no\.?|number)|hausnummer|haus-?nr\.?|numero de (?:casa|portal)'),
    ('flat', r'(?:nr|numer)\.? (?:lokalu|mieszkania)|\bflat\b|apartment|wohnungsnummer|\bpiso\b'),
    ('street', r'\bulic[aye]\b|\bul(?:\.|$)|\bstreet\b|\bstrasse\b|\bcalle\b'),
    ('commune', r'\bgmin[ay]\b|\bgemeinde\b|\bmunicipio\b|\bcommune\b'),
    ('county', r'\bpowiat\w*|\blandkreis\b|\bcounty\b'),
    ('region', r'wojewodztw\w+|bundesland|\bprovincia\b|voivodeship|\bprovince\b'),
    ('country', r'\bkraj(?:u)?\b|\b(?:nazwa )?panstw[oa]\b|\bcountry\b|\bland\b|\bpais\b'),
    ('address', r'(?<!e-mail )\badresu?\b(?! url)(?: zamieszkania| zameldowania| siedziby)*|zamieszkal\w+|\baddress\b|anschrift|\badresse\b|direccion|domicilio'),
    ('town', r'miejscowosc|\bmiast[oa]\b|\btown\b|\bcity\b|\b(?:wohn)?ort\b|\bstadt\b|localidad|ciudad|poblacion'),
))
CONSENT_RE = re.compile(r'zgod[aey]\b|zgadzam|wyraza\w*|oswiadcz\w*|upowazni\w*|potwierdz\w*|akcept\w*|zapozna\w*|zobowiazuj\w*|przyjmuj\w*|rezygn\w*|zrzek\w*|wnosze|wnioskuj\w*|'
                        r'consent|\bagree\w*|declar\w*|accept\w*|confirm\w*|authori[sz]\w*|einwillig\w*|zustimm\w*|einverstanden|erklar\w*|bestatig\w*|ermachtig\w*|'
                        r'consient\w*|acept\w*|autoriz\w*|confirmo')
SIGNATURE_RE = re.compile(r'\bpodpis\w*|\bsignature\b|\bsigned\b|unterschrift\w*|\bfirma del?\b|firmado|\bparaf\w+')
OFFICE_RE = re.compile(r'wypelnia (?:urzad|organ|pracownik|zus|bank)|adnotacje (?:urzed|organ|sluzb|zus)\w*|pieczat\w*|piecze[cn]\w*|przyjmujac\w+ (?:formularz|wniosek|deklaracj)\w*|'
                       r'for office(?:ial)? use|official use only|vom amt auszufullen|nur fur (?:amtliche|interne)|bearbeitungsvermerk\w*|a rellenar por la administracion|uso oficial')
PEOPLE = tuple((person, re.compile(pattern)) for person, pattern in (
    ('spouse', r'\b(?:wspol)?malzon(?:ek|ka|kiem|kowi|ki|ce|ku)\b|\bspouse\b|\behe(?:gatt|partner)\w*|\bconyuge\b'),
    ('child', r'\bdzieck\w*|\bdzieci\b|\bchild(?:ren)?\b|\bkind(?:er|es)?\b|\bhij[oa]s?\b'),
    ('other', r'\bplatnik\w*|pracodawc\w+|zaklad\w* pracy|pelnomocnik\w*|przedstawiciel\w*|reprezentuj\w+|\bwynajmujac\w+|sprzedawc\w+|\bsprzedajac\w+|zbywc\w+|nabywc\w+|kupujac\w+|zleceniobiorc\w+|odbiorc\w+|'
              r'osob\w+ prawn\w+|siedzib\w+|\bpsa\b|\bkota\b|zwierz\w+|zameldowan\w+|\bostatni\w+ (?:adres|miejsc)\w*|poprzedni\w* adres\w*|miejsc\w* pobytu|\bpobytu\b|last (?:known )?address|previous address|\bmatk[ia]\b|\bojc(?:a|iec)\b|opiekun\w*|swiad(?:ek|ka|kow)\b|dluznik\w*|osob\w+ (?:upowaznion|trzeci|kontaktow)\w+|organ\w*(?: podatkow\w+)?|doreczen\w*|korespondenc\w+|polozeni\w*|nieruchomosc\w*|dzialalnosc\w* gospodarcz\w*|'
              r'\bemployer\b|\battorney\b|representative|landlord|seller|buyer|witness|guardian|correspondence|arbeitgeber\w*|bevollmachtigt\w*|vertreter\w*|vermieter\w*|verkaufer\w*|kaufer\w*|zeuge\w*|zustell\w*|'
              r'empleador\w*|representante|arrendador\w*|vendedor\w*|comprador\w*|testigo\w*|notificacion\w*'),
))
OWNER_RE = re.compile(r'podatnik\w*|wnioskodawc\w+|wnioskujac\w+|skladajac\w+|ubezpieczon\w+|zglaszajac\w+|najemc\w+|applicant|taxpayer|antragsteller\w*|steuerpflichtig\w*|solicitante|contribuyente|twoj\w*|swoj\w*|\byour\b')
NUMBER_RE = re.compile(r'^\W*(?:[a-z]\.)?(?:\d{1,3}[a-z]?\.)+(?:\d{1,2}\.?)?\s*')
ASKED_RE = re.compile(r'\b(?:wpisz|podaj|enter|type)\b(.+)')
HINT_RE = re.compile(r'\([^()]*\)')
GLUE_RE = re.compile(r'\b(?:i|oraz|lub|albo|numer|nr|and|or|und|oder|y|o|wpisz|podaj|podatnika|twoj\w*|swoj\w*|swe|your|pelne|identyfikator|podatkow\w+|wnioskodawcy|osobist\w+|aktualn\w+|the|of|de|la|der|die|das)\b|[^a-z]')
LOOSE = 14
IDENTIFIERS = ('pesel', 'nip', 'regon', 'krs', 'id_card', 'passport')


def folded(text):
    plain = unicodedata.normalize('NFKD', (text or '').casefold().replace('ł', 'l'))
    return ' '.join(''.join(char for char in plain if not unicodedata.combining(char)).split())


def matches(text):
    found, taken = [], []
    for key, pattern in PATTERNS:
        for match in pattern.finditer(text):
            if match.end() > match.start() and not any(match.start() < end and start < match.end() for start, end in taken):
                found.append((match.start(), key))
                taken.append(match.span())
    left = ''.join(text[end:start] for (_, end), (start, _) in zip([(0, 0), *sorted(taken)], [*sorted(taken), (len(text), 0)], strict=True))
    return list(dict.fromkeys(key for _, key in sorted(found))), len(GLUE_RE.sub('', left))


def keys_of(label):
    text = NUMBER_RE.sub('', folded(label))
    keys, left = matches(HINT_RE.sub(' ', text))
    if not keys or left > LOOSE:
        asked = ASKED_RE.search(text)
        found, extra = matches(asked.group(1)) if asked else ([], left)
        if found and extra <= LOOSE:
            text, keys, left = asked.group(1), found, extra
    if not keys:
        keys, left = matches(text)
    if not keys or SKIP in keys:
        return (), False
    identifiers = [key for key in keys if key in IDENTIFIERS]
    if len(identifiers) > 1 and len(identifiers) == len(keys):
        return tuple(keys), True
    if len(keys) > 1 and '/' in text and 'company' in keys:
        return tuple(keys), True
    if left > LOOSE:
        return keys_first(text), False
    return tuple(keys), False


def keys_first(text):
    head = re.split(r'[.:;,(–]| - |\bwlasciw\w*|\bdo ktor\w+|\bw przypadku\b|\bif\b|\bfalls\b|\bsi\b', text, maxsplit=1)[0]
    found, left = matches(head)
    return tuple(found) if found and SKIP not in found and left <= LOOSE else ()


def person_of(texts):
    for text in reversed([folded(text) for text in texts]):
        for person, pattern in PEOPLE:
            if pattern.search(text):
                return person
        if OWNER_RE.search(text):
            return OWN
    return OWN


def person_before(text):
    text = folded(text)
    found = [(match.end(), person) for person, pattern in (*PEOPLE, (OWN, OWNER_RE)) for match in pattern.finditer(text)]
    return max(found)[1] if found else ''


def for_office(*texts):
    return any(OFFICE_RE.search(folded(text)) for text in texts)


def understand(field):
    label = field.label if keys_of(field.label)[0] else field.about
    text = folded(field.label or field.help)
    if field.kind == 'signature' or field.kind == 'text' and SIGNATURE_RE.search(text):
        field.guard, field.keys = SIGNATURE, ()
        return field
    if field.kind in ('check', 'radio'):
        field.guard = CONSENT if CONSENT_RE.search(folded(' '.join((field.label, field.help, field.group, *field.sections)))) else ''
        return field
    field.keys, field.either = keys_of(label)
    if field.keys in (('father_name',), ('mother_name',)):
        field.person = person_of(field.sections)
    else:
        named = person_of([field.about]) if any(pattern.search(folded(field.about)) for _, pattern in (*PEOPLE, (OWN, OWNER_RE))) else person_before(field.line)
        field.person = 'other' if field.row else named or person_of([*field.sections, field.group])
    if 'iban' in field.keys or 'iban' in matches(folded(field.about))[0]:
        field.guard = ACCOUNT
    return field
