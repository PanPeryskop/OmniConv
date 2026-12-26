import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BATCH = 8
WANTED = {'tags': 97, 'terms': 95, 'numbers': 100, 'answered': 100}
TERMS = {
    'pl': ('najemca', 'kaucja', 'protokół'), 'en': ('tenant', 'deposit', 'report'), 'de': ('Mieter', 'Kaution', 'Protokoll'),
    'es': ('inquilino', 'fianza', 'acta'), 'uk': ('орендар', 'застава', 'протокол'),
}
KEPT = 'Nordwind'
SENTENCES = {
    'pl': (
        'Najemca wpłaca <1>kaucję</1> w wysokości 2 500,00 zł do 10 stycznia 2026 r.',
        'Szczegóły opisuje <1>regulamin budynku</1><2/>, dostępny w biurze od 8:00 do 16:00.',
        'Najemca <1>nie może</1> podnajmować lokalu bez <2>pisemnej</2> zgody właściciela.',
        'Czynsz rośnie o 3,5% rocznie, ale nie więcej niż o 120 zł.',
        'Protokół podpisano 3.04.2025 w trzech egzemplarzach.',
        'Firma <1>Nordwind</1> odpowiada za naprawy pieca i instalacji.',
        'Zadzwoń pod numer 22 123 45 67 albo napisz na <1/>.',
        '<1>Uwaga:</1> nie otwieraj okna, gdy pada deszcz.',
        'Jeżeli najemca nie zapłaci w ciągu 14 dni, umowa wygasa.',
        'Wzór <1/> opisuje zależność między ciśnieniem a temperaturą.',
        'Na rysunku 4 widać <1>komórkę <2>roślinną</2></1> w powiększeniu 400 razy.',
        'Student musi oddać pracę do 15 czerwca, inaczej nie zaliczy przedmiotu.',
        'Spotkanie przeniesiono z 12 maja na 19 maja o 17:30.',
        'W tabeli 2 podano średnie z 1 250 pomiarów.',
        'Kaucja wraca do najemcy w ciągu 30 dni od oddania kluczy.',
        'Zamek jest wart 5 zł, a zamek w Malborku pochodzi z XIII wieku.',
        'Naciśnij <1/>, a potem wybierz <2>Zapisz jako</2>.',
        'Wynajmujący sprawdza licznik co 6 miesięcy i spisuje protokół.',
        'Nie wszystkie ptaki potrafią latać.',
        'Dawka to 0,5 mg na kilogram, nigdy więcej niż 40 mg na dobę.',
        'Koszt <1>netto</1> wynosi 1 000 €, a <2>brutto</2> 1 230 €.',
        'Zobacz też <1>rozdział 7</1> i <2>załącznik B</2>.',
        'Nordwind dostarczy sprzęt najpóźniej 1 września.',
        'Prosimy o potwierdzenie odbioru tej wiadomości.',
    ),
    'en': (
        'The tenant pays a <1>deposit</1> of €1,250.50 by 5 March 2026.',
        'See the <1>house rules</1><2/> for details, open from 8:00 to 16:00.',
        'The tenant <1>must not</1> sublet the flat without <2>written</2> consent.',
        'The rent rises by 3.5% a year, but never by more than 120 euros.',
        'Both sides signed the report on 3 April 2025.',
        '<1>Nordwind</1> will replace the boiler within 14 days.',
        '<1>Warning:</1> do not open the lid while the machine is running.',
        'Figure 4 shows a <1>plant <2>cell</2></1> magnified 400 times.',
        'Formula <1/> links pressure with temperature.',
        'Not all birds can fly.',
        'The dose is 0.5 mg per kilogram and never more than 40 mg a day.',
        'Press <1/> and choose <2>Save as</2>.',
    ),
    'de': (
        'Der Mieter zahlt eine <1>Kaution</1> von 1.250,50 € bis zum 5. März 2026.',
        'Einzelheiten stehen in der <1>Hausordnung</1><2/>, geöffnet von 8:00 bis 16:00 Uhr.',
        'Der Mieter darf die Wohnung <1>nicht</1> ohne <2>schriftliche</2> Zustimmung untervermieten.',
        'Die Miete steigt um 3,5 % pro Jahr, aber nie um mehr als 120 Euro.',
        'Das Protokoll wurde am 3. April 2025 unterschrieben.',
        '<1>Nordwind</1> tauscht den Heizkessel innerhalb von 14 Tagen aus.',
        '<1>Achtung:</1> Öffnen Sie den Deckel nicht, solange die Maschine läuft.',
        'Abbildung 4 zeigt eine <1>pflanzliche <2>Zelle</2></1> in 400-facher Vergrößerung.',
        'Die Formel <1/> verbindet Druck und Temperatur.',
        'Nicht alle Vögel können fliegen.',
        'Die Dosis beträgt 0,5 mg pro Kilogramm und nie mehr als 40 mg am Tag.',
        'Drücken Sie <1/> und wählen Sie <2>Speichern unter</2>.',
    ),
    'es': (
        'El inquilino paga una <1>fianza</1> de 1.250,50 € antes del 5 de marzo de 2026.',
        'Los detalles están en las <1>normas de la casa</1><2/>, abiertas de 8:00 a 16:00.',
        'El inquilino <1>no puede</1> subarrendar el piso sin permiso <2>por escrito</2>.',
        'El alquiler sube un 3,5 % al año, pero nunca más de 120 euros.',
        'Las dos partes firmaron el acta el 3 de abril de 2025.',
        '<1>Nordwind</1> cambiará la caldera en un plazo de 14 días.',
        '<1>Atención:</1> no abra la tapa mientras la máquina funciona.',
        'La figura 4 muestra una <1>célula <2>vegetal</2></1> ampliada 400 veces.',
        'La fórmula <1/> relaciona la presión con la temperatura.',
        'No todas las aves pueden volar.',
        'La dosis es de 0,5 mg por kilogramo y nunca más de 40 mg al día.',
        'Pulse <1/> y elija <2>Guardar como</2>.',
    ),
    'uk': (
        'Орендар сплачує <1>заставу</1> 1 250,50 € до 5 березня 2026 року.',
        'Подробиці описано в <1>правилах будинку</1><2/>, відкрито з 8:00 до 16:00.',
        'Орендар <1>не може</1> здавати квартиру без <2>письмової</2> згоди.',
        'Орендна плата зростає на 3,5% на рік, але не більше ніж на 120 євро.',
        'Обидві сторони підписали протокол 3 квітня 2025 року.',
        '<1>Nordwind</1> замінить котел протягом 14 днів.',
        '<1>Увага:</1> не відкривайте кришку, коли машина працює.',
        'На рисунку 4 показано <1>рослинну <2>клітину</2></1>, збільшену в 400 разів.',
        "Формула <1/> пов'язує тиск і температуру.",
        'Не всі птахи вміють літати.',
        'Доза становить 0,5 мг на кілограм і ніколи не більше 40 мг на добу.',
        'Натисніть <1/> і виберіть <2>Зберегти як</2>.',
    ),
}
DIRECTIONS = [('pl', other) for other in ('en', 'de', 'es', 'uk')] + [(other, 'pl') for other in ('en', 'de', 'es', 'uk')]


def kept_marks(text):
    from app.services.translation.tagged import singles
    return sorted(singles(text))


def glossary(source, target):
    return [(first, second, False) for first, second in zip(TERMS[source], TERMS[target])] + [(KEPT, KEPT, True)]


def run_direction(source, target, texts):
    from app.services.translation.checks import mentions
    from app.services.translation.engine import Translator
    from app.services.translation.tagged import TAG
    first = {}

    class Watched(Translator):
        def settle(self, part, text, before):
            first[part['text']] = self.judge(part, text)
            return super().settle(part, text, before)

    terms, rows, started = glossary(source, target), [], time.monotonic()
    translator = Watched((source, target), {'tone': 'normal', 'numbers': 'target'}, terms)
    for at in range(0, len(texts), BATCH):
        parts = [{'text': text, 'kept': kept_marks(text), 'limit': None} for text in texts[at:at + BATCH]]
        for part, answer in zip(parts, translator.translate(parts)):
            rows.append({
                'from': source, 'to': target, 'source': part['text'], 'target': answer['text'], 'first': first[part['text']], 'reasons': answer['reasons'],
                'tagged': bool(TAG.search(part['text'])), 'termed': any(term in part['text'] if kept else mentions(term, part['text']) for term, _wanted, kept in terms),
                'numbered': any(letter.isdigit() for letter in TAG.sub('', part['text'])),
            })
    return rows, time.monotonic() - started


def share(rows, bad, field='reasons'):
    return 100 * sum(not set(bad) & set(row[field]) for row in rows) / len(rows) if rows else 100


def rates(rows):
    tagged, termed, numbered = ([row for row in rows if row[name]] for name in ('tagged', 'termed', 'numbered'))
    return {
        'tags_first': share(tagged, ('tag', 'style', 'missing'), 'first'), 'tags': share(tagged, ('tag', 'style', 'missing')), 'terms': share(termed, ('term', 'missing')),
        'numbers': share(numbered, ('number', 'date', 'currency', 'missing')), 'answered': share(rows, ('missing', 'language')), 'clean': 100 * sum(not row['reasons'] for row in rows) / len(rows),
    }


def translate_file(path, options, out):
    from app.services.steps.core import STEPS, Context, Item

    class Watched(Context):
        items, asked = (), 0

        def review(self, _kind, _title, items, *_others, **_more):
            self.items = items

        def hold(self, worker):
            if hasattr(worker, 'request'):
                ask = worker.request

                def counted(*given, **named):
                    self.asked += 1
                    return ask(*given, **named)
                worker.request = counted
            return super().hold(worker)

    step, started = STEPS['translate'], time.monotonic()
    wrong = [f'{name}={value}' for name, value in options.items() if name not in step.options or step.options[name]['type'] == 'choice' and value not in step.options[name]['values']]
    if wrong:
        raise SystemExit(f'Unknown options: {", ".join(wrong)}')
    chosen = {name: rule['default'] for name, rule in step.options.items()} | {'remember': False} | options
    with tempfile.TemporaryDirectory(prefix='translation_quality_', ignore_cleanup_errors=True) as folder:
        context = Watched(folder, 'en', on_progress=lambda share, _phase=None: print(f'\r{share:5.1f}%', end='', flush=True))
        made = step.run(Item(str(path), path.name), chosen, context)
        saved = [Path(shutil.copy(item.path, out / item.name)) for item in made]
    return saved, context, time.monotonic() - started


def check_files(paths, options, out):
    out.mkdir(parents=True, exist_ok=True)
    failed = False
    for path in paths:
        print(f'\n{path.name}')
        try:
            saved, context, seconds = translate_file(path, options, out)
        except Exception as error:
            failed = True
            print(f'\r  failed: {getattr(error, "code", "")} {error}')
            continue
        unsure = [item for item in context.items if item['unsure']]
        print(f'\r  {seconds:.1f} s, {context.asked} questions to the model, {len(context.items)} pieces, {len(unsure)} to check')
        print('  ' + ', '.join(str(file) for file in saved))
        for note in context.notes:
            print(f'  {note["code"]}: {note["count"]}')
        for item in unsure:
            print(f'\n  {item["reason"]} (page {item["place"].get("page") or "-"})\n    {item["before"]}\n    {item["value"]}')
        rows = [{name: item[name] for name in ('before', 'value', 'unsure', 'reason')} for item in context.items]
        (out / f'{path.name}.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'\nAll translated pieces are next to the files, as JSON: {out}')
    return failed


def option(text):
    name, sign, value = text.partition('=')
    if not sign:
        raise argparse.ArgumentTypeError('write it as name=value, for example output=docx')
    return name, value


def main():
    parser = argparse.ArgumentParser(description='Checks how well the chosen model translates. LM Studio must be running with the model loaded.')
    parser.add_argument('--only', help='one direction, for example pl-en')
    parser.add_argument('--limit', type=int, default=0, help='sentences for each direction')
    parser.add_argument('--file', type=Path, nargs='+', help='translates these files just like the app does, and tells the time and the places to check')
    parser.add_argument('--to', default='en', help='language of the translated files')
    parser.add_argument('--option', type=option, action='append', default=[], help='option of the translation, for example output=docx or form=pages')
    parser.add_argument('--out', help='file for all answers, JSON; with --file a folder for the results')
    given = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    from app.services.llm import LLMService
    if given.file:
        print(f'Model: {LLMService.text_model()}')
        return check_files([path.resolve() for path in given.file], {'target': given.to, **dict(given.option)}, Path(given.out or Path(tempfile.gettempdir()) / 'translation_quality'))
    directions = [pair for pair in DIRECTIONS if not given.only or '-'.join(pair) == given.only]
    if not directions:
        parser.error(f'Unknown direction, use one of: {", ".join("-".join(pair) for pair in DIRECTIONS)}')
    print(f'Model: {LLMService.text_model()}')
    names, every = ('tags_first', 'tags', 'terms', 'numbers', 'answered', 'clean'), []
    print(f'{"":8}{"count":>6}' + ''.join(f'{name:>12}' for name in names) + f'{"seconds":>9}')
    for source, target in directions:
        rows, seconds = run_direction(source, target, SENTENCES[source][:given.limit or None])
        every += rows
        print(f'{source}-{target:5}{len(rows):>6}' + ''.join(f'{rates(rows)[name]:>11.1f}%' for name in names) + f'{seconds:>9.1f}')
    total = rates(every)
    print(f'{"all":8}{len(every):>6}' + ''.join(f'{total[name]:>11.1f}%' for name in names))
    for row in every:
        if row['reasons']:
            print(f'\n{row["from"]}-{row["to"]} {", ".join(row["reasons"])}\n  {row["source"]}\n  {row["target"]}')
    out = Path(given.out or Path(tempfile.gettempdir()) / 'translation_quality.json')
    out.write_text(json.dumps(every, ensure_ascii=False, indent=2), encoding='utf-8')
    missed = [f'{name} {total[name]:.1f}% < {wanted}%' for name, wanted in WANTED.items() if total[name] < wanted]
    print(f'\nAll answers, to read the meaning: {out}')
    print('Below the goal: ' + '; '.join(missed) if missed else 'All goals reached')
    return bool(missed)


if __name__ == '__main__':
    sys.exit(main())
