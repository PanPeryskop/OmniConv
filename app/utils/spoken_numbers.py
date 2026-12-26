import re

WORDS = (
    (1, r'jed(?:en|n\w{1,3})|pierwsz\w+|one|first|einen?|einem|eins|erste[nrs]?|uno?|una|primer[ao]?'),
    (2, r'dwa|dwie|dw[óo]ch|dwu|dwom|drug\w{1,3}|two|second|zwei|zweite[nrs]?|dos|segund[ao]'),
    (3, r'trzy|trzech|trzem|trzeci\w*|three|third|drei|dritte[nrs]?|tres|tercer[ao]?'),
    (4, r'czter(?:y|ech|em)|czwart\w+|four|fourth|vier|vierte[nrs]?|cuatro|cuart[ao]'),
    (5, r'pię(?:ć|ciu)|piąt\w{1,3}|five|fifth|fünf|fünfte[nrs]?|cinco|quint[ao]'),
    (6, r'sześ(?:ć|ciu)|szóst\w+|six|sixth|sechs|sechste[nrs]?|seis|sext[ao]'),
    (7, r'siedem|siedmiu|siódm\w+|seven|seventh|sieben|siebte[nrs]?|siete|séptim[ao]'),
    (8, r'osiem|ośmiu|ósm\w+|eight|eighth|acht|achte[nrs]?|ocho|octav[ao]'),
    (9, r'dziewię(?:ć|ciu)|dziewiąt\w{1,3}|nine|ninth|neun|neunte[nrs]?|nueve|noven[ao]'),
    (10, r'dziesię(?:ć|ciu)|dziesiąt\w{1,3}|ten|tenth|zehn|zehnte[nrs]?|diez|décim[ao]'),
    (11, r'jedena(?:ście|stu)|jedenast\w+|eleven(?:th)?|elf|elfte[nrs]?|once'),
    (12, r'dwanaście|dwunast\w+|twelve|twelfth|zwölf|zwölfte[nrs]?|doce'),
    (13, r'trzynaście|trzynast\w+|thirteen(?:th)?|dreizehn(?:te[nrs]?)?|trece'),
    (14, r'czternaście|czternast\w+|fourteen(?:th)?|vierzehn(?:te[nrs]?)?|catorce'),
    (15, r'piętnaście|piętnast\w+|fifteen(?:th)?|fünfzehn(?:te[nrs]?)?|quince'),
    (16, r'szesnaście|szesnast\w+|sixteen(?:th)?|sechzehn(?:te[nrs]?)?|dieciséis'),
    (17, r'siedemnaście|siedemnast\w+|seventeen(?:th)?|siebzehn(?:te[nrs]?)?|diecisiete'),
    (18, r'osiemnaście|osiemnast\w+|eighteen(?:th)?|achtzehn(?:te[nrs]?)?|dieciocho'),
    (19, r'dziewiętnaście|dziewiętnast\w+|nineteen(?:th)?|neunzehn(?:te[nrs]?)?|diecinueve'),
    (20, r'dwadzieścia|dwudziest\w+|twent(?:y|ieth)|zwanzig(?:ste[nrs]?)?|veinte'),
    (30, r'trzydzieści|trzydziest\w+|thirt(?:y|ieth)|dreißig(?:ste[nrs]?)?|treinta'),
    (40, r'czterdzieści|czterdziest\w+|fort(?:y|ieth)|vierzig(?:ste[nrs]?)?|cuarenta'),
    (50, r'pięćdziesiąt\w{0,3}|pięćdziesięciu|fift(?:y|ieth)|fünfzig(?:ste[nrs]?)?|cincuenta'),
    (60, r'sześćdziesiąt\w{0,3}|sześćdziesięciu|sixt(?:y|ieth)|sechzig(?:ste[nrs]?)?|sesenta'),
    (70, r'siedemdziesiąt\w{0,3}|siedemdziesięciu|sevent(?:y|ieth)|siebzig(?:ste[nrs]?)?|setenta'),
    (80, r'osiemdziesiąt\w{0,3}|osiemdziesięciu|eight(?:y|ieth)|achtzig(?:ste[nrs]?)?|ochenta'),
    (90, r'dziewięćdziesiąt\w{0,3}|dziewięćdziesięciu|ninet(?:y|ieth)|neunzig(?:ste[nrs]?)?|noventa'),
    (100, r'sto|stu|hundred|hundert|einhundert|cien|ciento'),
    (200, r'dwieście|dwustu|zweihundert|doscient[ao]s'),
    (300, r'trzysta|trzystu|dreihundert|trescient[ao]s'),
    (400, r'czterysta|czterystu|vierhundert|cuatrocient[ao]s'),
    (500, r'pięćset|pięciuset|fünfhundert|quinient[ao]s'),
    (600, r'sześćset|sześciuset|sechshundert|seiscient[ao]s'),
    (700, r'siedemset|siedmiuset|siebenhundert|setecient[ao]s'),
    (800, r'osiemset|ośmiuset|achthundert|ochocient[ao]s'),
    (900, r'dziewięćset|dziewięciuset|neunhundert|novecient[ao]s'),
    (1000, r'tysiąc\w{0,3}|tysięcy|thousand|tausend|eintausend|mil'),
    (1000000, r'milion\w{0,3}|million(?:en)?|millón|millones'),
)
VALUES = re.compile('|'.join(f'(?P<n{value}>{forms})' for value, forms in WORDS), re.I)
GERMAN = re.compile(r'(ein|zwei|drei|vier|fünf|sechs|sieben|acht|neun)und(\w+)', re.I)
SPANISH = re.compile(r'veinti(\w+)', re.I)
WORD = re.compile(r'[^\W\d_]+')
JOINING = {'and', 'y', 'und'}


def value_of(word):
    found = VALUES.fullmatch(word)
    if found:
        return int(found.lastgroup[1:])
    german, spanish = GERMAN.fullmatch(word), SPANISH.fullmatch(word)
    if german:
        units, tens = value_of('eins' if german[1].lower() == 'ein' else german[1]), value_of(german[2])
        return tens + units if tens and 20 <= tens <= 90 else None
    if spanish:
        units = value_of({'dós': 'dos', 'trés': 'tres', 'séis': 'seis', 'ún': 'un'}.get(spanish[1].lower(), spanish[1]))
        return 20 + units if units and units < 10 else None
    return None


def joined(run):
    whole = part = 0
    last = None
    for value in run:
        if value >= 1000:
            whole, part, last = whole + (part or 1) * value, 0, None
        elif value == 100 and last and last < 10:
            part, last = part - last + last * 100, 100
        elif last is not None and (value >= last or 10 <= last < 20 or last < 10):
            yield whole + part
            whole, part, last = 0, value, value
        else:
            part, last = part + value, value
    yield whole + part


def spoken_numbers(text):
    found, run, end = set(), [], 0
    for word in WORD.finditer(text):
        value = value_of(word[0])
        near = not text[end:word.start()].strip(' \u00a0-')
        if run and (not near or value is None and word[0].lower() not in JOINING):
            found.update([*joined(run), *run])
            run = []
        if value is not None:
            run.append(value)
        end = word.end()
    return found | ({*joined(run), *run} if run else set())
