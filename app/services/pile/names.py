import re

MOST_NAME = 90
SUBJECT_RE = re.compile(r'^(?:dotyczy|temat|sprawa|betreff|betr\.|subject|re|asunto)\s*:\s*', re.I)
UNSAFE_RE = re.compile(r'[<>:"|?*\x00-\x1f]')


def tidy(text):
    text = UNSAFE_RE.sub(' ', re.sub(r'\s*[/\\]\s*', '-', text or ''))
    text = ' '.join(text.split()).strip(' .,;-–_')
    if len(text) > MOST_NAME:
        text = text[:MOST_NAME].rsplit(' ', 1)[0].strip(' .,;-–_') or text[:MOST_NAME]
    return text


def name_of(facts, text=None, amount=''):
    title = SUBJECT_RE.sub('', facts.title) if text is None else text
    return tidy(' '.join(part for part in (facts.day, title, amount) if part))
