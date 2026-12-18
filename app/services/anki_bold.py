import re

MIN_LETTERS = 3
MAX_LENGTH = 80
CONTEXT = 24
MAX_SHARE = 0.3
MARKED_RE = re.compile(r'(?<![\w)*])\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*(?![\w(*])')


def flat(text):
    return ' '.join(text.split())


def line_phrases(line):
    if all(bold for text, bold in line if text.strip()):
        return []
    found, phrase, before = [], '', ''
    for text, bold in [*line, ('', False)]:
        if bold or (phrase and text and not text.strip()):
            phrase += text
            continue
        clean = flat(phrase).strip('.,:;()[]„”"')
        if sum(char.isalnum() for char in clean) >= MIN_LETTERS and len(clean) <= MAX_LENGTH:
            found.append({'text': clean, 'before': flat(before + phrase[:phrase.find(clean.split()[0])])[-CONTEXT:]})
        before += phrase + text
        phrase = ''
    return found


def phrases(lines):
    return [phrase for line in lines for phrase in line_phrases(line)]


def pattern(text):
    return r'\s*'.join(re.escape(word) for word in text.split())


def spans(text, bold):
    found = []
    for phrase in bold:
        body = rf'({pattern(phrase["text"])})(?!\w)'
        start = rf'{pattern(phrase["before"])}\s*' if phrase['before'] else r'(?:^|\n)\s*'
        match = next((match for match in re.finditer(start + body, text) if match.span(1) not in found), None)
        if match:
            found.append(match.span(1))
    joined = []
    for start, end in sorted(found):
        if joined and not text[joined[-1][1]:start].strip():
            joined[-1] = (joined[-1][0], max(end, joined[-1][1]))
        else:
            joined.append((start, end))
    return joined if sum(end - start for start, end in joined) <= MAX_SHARE * len(text) else []


def mark(text, places):
    for start, end in reversed(places):
        if '*' not in text[start:end] and '\n' not in text[start:end]:
            text = f'{text[:start]}**{text[start:end]}**{text[end:]}'
    return text


def unmark(text):
    return MARKED_RE.sub(r'\1', text)
