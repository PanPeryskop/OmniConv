import re

MATH_RE = re.compile(r'\\\(.+?\\\)|\\\[.+?\\\]', re.S)
GROUP = r'\{[^{}]*\}'
for _ in range(3):
    GROUP = rf'\{{(?:[^{{}}]|{GROUP})*\}}'
WORDS = r'\\(?:text|textrm|textbf|textit|mathrm|operatorname)'
TEXT_RE = re.compile(rf'{WORDS}\s*\{{([^{{}}\\$^_]*)\}}')
TEXT_START_RE = re.compile(rf'{WORDS}\s*\{{')
TEXT_ONLY_RE = re.compile(rf'(?=.*{WORDS})(?:\s|{TEXT_RE.pattern}|[\d.,%:]|\\[ ,;])+', re.S)
ORPHAN_RE = re.compile(r'(?<!\\)\$(?=\s*\\[a-zA-Z(])|(?<=\})\$')
OPEN_RE = re.compile(r'(?<!\\)\\[()\[\]]')
JOINING_RE = re.compile(r'(?:[ \t]+(?:i|w|to|na|od|do|dla|and|or|is|in|of|for|und|ist|es|de))+$')
POWER_RE = re.compile(rf'[\d.,]+(?:\s*[·⋅×]\s*\d+)?\^{GROUP}')
LOOSE_RE = re.compile(
    r'(?:[\w(\[⟨][^\s\\{}$]*[ \t]*(?:[=+\-−<>·→][ \t]*)?)?\\[a-zA-Z]{2,}'
    rf'(?:{GROUP}|[^\w\s,.;{{}}$]|[\w^_]|\s*\\[a-zA-Z]+|[ \t]*[=+\-−<>·→][ \t]*|[ \t]+(?=[\w(]{{1,3}}(?:[\s^_=+)]|$)))*'
)


def opened(text):
    depth = 0
    for char in re.sub(r'\\[{}]', '', text):
        depth += (char == '{') - (char == '}')
        if depth < 0:
            return -1
    return depth


def balanced(text):
    return opened(text) == 0


def plain(formula):
    if not TEXT_ONLY_RE.fullmatch(formula):
        return None
    return re.sub(r'[ \t]+', ' ', re.sub(r'\\[ ,;]', ' ', TEXT_RE.sub(r'\1', formula)))


def without_open_text(text):
    done, at = '', 0
    while found := TEXT_START_RE.search(text, at):
        line = text.find('\n', found.end())
        rest = text[found.end():line if line >= 0 else len(text)]
        closed = opened(f'{{{rest}') <= 0 or re.match(rf'(?:[^{{}}]|{GROUP})*\}}', rest)
        done += text[at:found.end() if closed else found.start()]
        at = found.end() + (not closed and done.endswith(' ') and rest.startswith(' '))
    return done + text[at:]


def wrapped(text):
    pattern = LOOSE_RE if re.search(r'\\[a-zA-Z]{2,}', text) else POWER_RE

    def wrap(match):
        whole, before = match.group(), text[text.rfind('\n', 0, match.start()) + 1:match.start()]
        if text[match.end():match.end() + 1] == '{' or not balanced(whole) or opened(before) > 0:
            return whole
        formula = JOINING_RE.sub('', whole)
        words = plain(formula)
        if words and text[match.start() + len(formula):][:1].isspace():
            words = words.rstrip()
        return (f'\\({formula}\\)' if words is None else words) + whole[len(formula):]

    return pattern.sub(wrap, text)


def outside(text, change):
    parts, at = [], 0
    for match in MATH_RE.finditer(text):
        parts += [change(text[at:match.start()]), match.group()]
        at = match.end()
    return ''.join(parts) + change(text[at:])


def unwrapped(text):
    return MATH_RE.sub(lambda match: match.group() if balanced(match.group()) else match.group()[2:-2], text)


def repaired(text):
    text = ORPHAN_RE.sub('', unwrapped(text)) if '\\' in text else text
    text = outside(text, lambda part: wrapped(without_open_text(OPEN_RE.sub('', part))))
    return MATH_RE.sub(lambda match: match.group() if (words := plain(match.group()[2:-2])) is None else words.strip(), text)


def is_broken(text):
    return '$\\(' in text or any(not balanced(formula) for formula in MATH_RE.findall(text))


def mended(value):
    if isinstance(value, str):
        return repaired(value) if '\\(' in value and is_broken(value) else value
    if isinstance(value, list):
        return [mended(item) for item in value]
    if isinstance(value, dict):
        return {key: mended(item) for key, item in value.items()}
    return value
