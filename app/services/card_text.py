import html
import re

from .markdown_doc import FORMULA

PIECE_RE = re.compile(rf'`[^`\n]+`|{FORMULA.pattern}', re.S)
GAP_START_RE = re.compile(r'\{\{c\d+::')
BOLD_RE = re.compile(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', re.S)
ITALIC_RE = re.compile(r'(?<![\w*])\*([^\s*](?:[^*\n]*[^\s*])?)\*(?![\w*])')
KEPT_RE = re.compile('\0(\\d+)\0')


def spaced(text):
    return re.sub(r'\}(?=\})', '} ', text)


def mathjax(formula):
    size = 2 if formula[0] == '\\' or formula.startswith('$$') else 1
    inner = re.sub(r'\s*\n\s*', ' ', formula[size:-size])
    start, end = (r'\[', r'\]') if formula.startswith(('$$', r'\[')) else (r'\(', r'\)')
    return f'{start}{inner}{end}'


def with_mathjax(text):
    return PIECE_RE.sub(lambda match: match[0] if match[0][0] == '`' else mathjax(match[0]), text)


def gap_end(text, at):
    depth = 0
    while at < len(text):
        if text[at] == '{':
            depth += 1
        elif text[at] == '}' and depth:
            depth -= 1
        elif text.startswith('}}', at):
            return at
        at += 1
    return None


def safe_gaps(text):
    parts, at = [], 0
    while found := GAP_START_RE.search(text, at):
        end = gap_end(text, found.end())
        inner = text[found.end():end] if end else ''
        if not inner or GAP_START_RE.search(inner):
            parts.append(text[at:found.end()])
            at = found.end()
            continue
        inner = spaced(inner)
        parts += [text[at:found.end()], inner, ' ' if inner.endswith('}') else '', '}}']
        at = end + 2
    return ''.join(parts) + text[at:]


def plain_html(text):
    return html.escape(text, quote=False).replace('\r\n', '\n').replace('\n', '<br>')


def card_html(text):
    kept = []

    def keep(match):
        piece = match[0]
        kept.append(f'<code>{plain_html(piece[1:-1])}</code>' if piece[0] == '`' else plain_html(mathjax(piece)))
        return f'\0{len(kept) - 1}\0'
    text = plain_html(PIECE_RE.sub(keep, text.replace('\0', '')))
    text = ITALIC_RE.sub(r'<i>\1</i>', BOLD_RE.sub(r'<b>\1</b>', text))
    return KEPT_RE.sub(lambda match: kept[int(match[1])], text)
