import re

from ..office_links import UnsafeDocument

TOKEN = re.compile(rb"\\([a-zA-Z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([\r\n]+)|([^\\{}\r\n]+)|(\\)", re.S)
HEADER = b'{\\rt'
DROPPED = {
    b'template', b'objdata', b'objclass', b'objname', b'datastore', b'filetbl', b'file', b'subdocument', b'mailmerge', b'fontemb', b'fontfile',
    b'hlsrc', b'hlinkbase', b'hlloc', b'hlfr', b'passwordhash', b'nonshppict',
}
UNWRAPPED = {b'object', b'result'}
OUTSIDE_PROPERTIES = {b'pibname', b'pibflags', b'pihlshape', b'fillblipname', b'fillblipflags', b'linefillblipname', b'linefillblipflags'}
FIELDS = {'HYPERLINK', 'TOC', 'PAGEREF', 'REF', 'PAGE', 'NUMPAGES', 'SECTIONPAGES', 'SEQ', 'DATE', 'TIME', 'SYMBOL', 'STYLEREF', 'NOTEREF', 'FORMTEXT', 'FORMCHECKBOX', 'FORMDROPDOWN', 'EQ', 'TITLE', 'AUTHOR'}
MAX_DEPTH = 5000


def tokens(data):
    at, size = 0, len(data)
    while at < size:
        found = TOKEN.match(data, at)
        if not found:
            break
        word, value, byte, sign, brace, line, text, _alone = found.groups()
        end = found.end()
        if word == b'bin' and value and int(value) > 0:
            end += int(value)
        yield data[at:end], word, int(value) if value else None, byte, sign, brace, text
        at = end


def letters_of(word, value, byte, sign, text):
    if text:
        return text
    if byte:
        return bytes([int(byte, 16)])
    if sign in (b'\\', b'{', b'}'):
        return sign
    if word == b'u' and value is not None:
        code = value % 65536
        return bytes([code]) if code < 128 else b'?'
    return b''


def field_allowed(text):
    words = text.decode('latin-1').split()
    return not words or words[0].upper() in FIELDS


def cleaned(data):
    if not data.lstrip().startswith(HEADER):
        raise UnsafeDocument('This is not an RTF file')
    out, groups = [], []
    for raw, word, value, byte, sign, brace, text in tokens(data[data.index(HEADER):]):
        if brace == b'{':
            if len(groups) >= MAX_DEPTH:
                raise UnsafeDocument('The file has too many groups inside each other')
            groups.append({'start': len(out), 'drop': False, 'field': False, 'name': False, 'text': bytearray()})
            out.append(raw)
            continue
        if brace == b'}':
            if not groups:
                break
            group = groups.pop()
            above = groups[-1] if groups else None
            if group['name'] and bytes(group['text']).strip().lower() in OUTSIDE_PROPERTIES and above:
                above['drop'] = True
            if group['drop'] or group['field'] and not field_allowed(group['text']):
                del out[group['start']:]
            else:
                out.append(raw)
                if above:
                    above['text'] += group['text']
            if not groups:
                break
            continue
        if not groups:
            break
        group = groups[-1]
        name = word.lower() if word else None
        if name in DROPPED:
            group['drop'] = group['drop'] or len(groups) > 1
            continue
        if name in UNWRAPPED or name and name.startswith(b'obj'):
            continue
        group['field'] = group['field'] or name == b'fldinst'
        group['name'] = group['name'] or name == b'sn'
        group['text'] += letters_of(word, value, byte, sign, text)
        out.append(raw)
    out.append(b'}' * len(groups))
    return b''.join(out)
