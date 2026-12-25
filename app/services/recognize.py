import codecs
import re

from ..utils.exceptions import CodedError
from ..utils.file_handler import get_file_extension
from .repair.sniff import START, WEB, picture_kind

PROGRAMS = {
    'docm': ('Word', 'DOCX'), 'dotx': ('Word', 'DOCX'), 'dotm': ('Word', 'DOCX'),
    'xlsm': ('Excel', 'XLSX'), 'xltx': ('Excel', 'XLSX'), 'xltm': ('Excel', 'XLSX'), 'xlsb': ('Excel', 'XLSX'),
    'pptm': ('PowerPoint', 'PPTX'), 'potx': ('PowerPoint', 'PPTX'), 'potm': ('PowerPoint', 'PPTX'), 'ppsx': ('PowerPoint', 'PPTX'), 'ppsm': ('PowerPoint', 'PPTX'),
    'pages': ('Pages', 'DOCX'), 'numbers': ('Numbers', 'XLSX'), 'key': ('Keynote', 'PPTX'),
    'pub': ('Publisher', 'PDF'), 'vsd': ('Visio', 'PDF'), 'mpp': ('Microsoft Project', 'PDF'), 'mht': ('Chrome', 'PDF'), 'mhtml': ('Chrome', 'PDF'),
}
CAMERAS = ('cr2', 'cr3', 'nef', 'nrw', 'arw', 'dng', 'raf', 'orf', 'rw2', 'pef', 'srw')
MARKS = (
    (b'8BPS\0\x01', 'psd'), (b'\0\0\x01\0', 'ico'), (b'ID3', 'mp3'), (b'\xff\xfb', 'mp3'), (b'\xff\xf3', 'mp3'), (b'\xff\xfa', 'mp3'), (b'\xff\xf2', 'mp3'),
    (b'\xff\xf1', 'aac'), (b'\xff\xf9', 'aac'), (b'fLaC', 'flac'), (b'wvpk', 'wv'), (b'MAC ', 'ape'), (b'FLV\x01', 'flv'), (b'\0\0\x01\xba', 'mpg'),
    (b'\x30\x26\xb2\x75\x8e\x66\xcf\x11', 'wmv'), (b'\x1f\x8b', 'gz'), (b'BZh', 'bz2'), (b'\xfd7zXZ\0', 'xz'),
)
REFUSED = (
    (b'7z\xbc\xaf\x27\x1c', 'err_kind_archive', {'kind': '7Z'}), (b'Rar!', 'err_kind_archive', {'kind': 'RAR'}),
    (b'\x28\xb5\x2f\xfd', 'err_kind_archive', {'kind': 'ZST'}), (b'MSCF', 'err_kind_archive', {'kind': 'CAB'}),
    (b'MZ', 'err_kind_program', {}), (b'\x7fELF', 'err_kind_program', {}),
    (b'\0\x01\0\0Standard ', 'err_kind_database', {}), (b'SQLite format 3\0', 'err_kind_database', {}),
    (b'\0\x01\0\0', 'err_kind_font', {}), (b'OTTO', 'err_kind_font', {}), (b'wOFF', 'err_kind_font', {}), (b'wOF2', 'err_kind_font', {}), (b'ttcf', 'err_kind_font', {}),
    (b'\xff\x0a', 'err_kind_photo', {'kind': 'JPEG XL'}), (b'\0\0\0\x0cJXL ', 'err_kind_photo', {'kind': 'JPEG XL'}), (b'\0\0\0\x0cjP  ', 'err_kind_photo', {'kind': 'JPEG 2000'}),
    (b'FUJIFILMCCD-RAW', 'err_kind_photo', {'kind': 'RAW'}), (b'IIRO', 'err_kind_photo', {'kind': 'RAW'}), (b'IIU\0', 'err_kind_photo', {'kind': 'RAW'}),
    (b'8BPS\0\x02', 'err_kind_save_as', {'program': 'Photoshop', 'format': 'PSD'}), (b'%!PS', 'err_kind_save_as', {'program': 'Illustrator', 'format': 'PDF'}),
    (b'\x06\x06\xed\xf5', 'err_kind_save_as', {'program': 'InDesign', 'format': 'PDF'}), (b'AC10', 'err_kind_save_as', {'program': 'AutoCAD', 'format': 'PDF'}),
    (b'\xe4\x52\x5c\x7b', 'err_kind_save_as', {'program': 'OneNote', 'format': 'PDF'}), (b'AT&TFORM', 'err_kind_save_as', {'program': 'DjVu', 'format': 'PDF'}),
)
OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
OLE_STREAMS = (('WordDocument', 'doc'), ('PowerPoint Document', 'ppt'), ('Workbook', 'xls'))
OLE_NAMES = {'dot': 'doc', 'pps': 'ppt', 'pot': 'ppt', 'xlt': 'xls'}
OPEN_DOCUMENTS = ((b'opendocument.text', 'odt'), (b'opendocument.spreadsheet', 'ods'), (b'opendocument.presentation', 'odp'))
OFFICE_PARTS = ((b'word/', 'docx', 'docm'), (b'xl/', 'xlsx', 'xlsm'), (b'ppt/', 'pptx', 'pptm'))
MAIL = re.compile(rb'(?:From|Received|Return-Path|Delivered-To|MIME-Version|Message-ID|X-[\w-]+): ?\S', re.I)
FIRST_TAG = re.compile(rb'<([A-Za-z][\w:-]*)')
NOTEBOOK = re.compile(rb'"(?:nbformat|cell_type)"\s*:')
CONTROLS = re.compile(r'[\0-\x08\x0e-\x1a\x1c-\x1f\x7f]')
ENDING = re.compile(r'\.[A-Za-z][A-Za-z0-9]{0,9}$')


def refuse(code, **details):
    raise CodedError(code, 'This kind of file is not supported', **details)


def made_in(program, kind):
    refuse('err_kind_save_as', program=program, format=kind)


def is_text(head):
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return True
    try:
        text = codecs.getincrementaldecoder('utf-8')().decode(head)
    except UnicodeDecodeError:
        text = head.decode('latin-1')
        if sum(byte < 128 for byte in head) < len(head) * 0.6:
            return False
    return bool(text.strip()) and not CONTROLS.search(text)


def text_kind(head, end, claimed):
    if head.startswith(b'{\\rtf'):
        return 'rtf'
    first = FIRST_TAG.search(head)
    if head[:80].lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'<') and first and first[1] in (b'svg', b'svg:svg'):
        return 'svg'
    if WEB.match(head):
        return 'html'
    if head.lstrip().startswith(b'{') and NOTEBOOK.search(head + end) and b'"cells"' in head + end:
        return 'ipynb'
    if MAIL.match(head) and len(MAIL.findall(head[:4096])) > 1:
        if claimed in PROGRAMS:
            made_in(*PROGRAMS[claimed])
        refuse('err_kind_mail')
    return 'txt'


def ole_kind(data, claimed):
    def has(name):
        return name.encode('utf-16-le') in data
    if has('EncryptedPackage'):
        refuse('err_office_password')
    if has('__properties_version1.0') or claimed == 'msg':
        refuse('err_kind_mail')
    if has('VisioDocument'):
        made_in(*PROGRAMS['vsd'])
    if has('Quill'):
        made_in(*PROGRAMS['pub'])
    if claimed in PROGRAMS:
        made_in(*PROGRAMS[claimed])
    if claimed in ('msi', 'msp'):
        refuse('err_kind_program')
    kind = next((kind for name, kind in OLE_STREAMS if has(name)), OLE_NAMES.get(claimed))
    return kind or refuse('err_kind_unknown')


def zip_kind(head, end, claimed):
    data = head + end
    start = head[:200]
    if b'application/epub+zip' in start:
        return 'epub'
    if b'mimetypeapplication/vnd.oasis' in start:
        return next((kind for mark, kind in OPEN_DOCUMENTS if mark in start), None) or made_in('LibreOffice', 'PDF')
    if b'collection.anki2' in data:
        made_in('Anki', 'TXT')
    if b'.iwa' in data:
        made_in(*PROGRAMS.get(claimed, ('Pages', 'PDF')))
    if b'visio/' in data:
        made_in(*PROGRAMS['vsd'])
    if b'AndroidManifest.xml' in data or b'META-INF/MANIFEST.MF' in data:
        refuse('err_kind_program')
    if b'.fdseq' in data:
        made_in('XPS Viewer', 'PDF')
    if b'[Content_Types].xml' in data:
        for folder, kind, macros in OFFICE_PARTS:
            if folder in data:
                if claimed in PROGRAMS or folder + b'vbaProject.bin' in data:
                    made_in(*PROGRAMS.get(claimed, PROGRAMS[macros]))
                return kind
    return 'zip'


def media_kind(head):
    if head.startswith(b'RIFF'):
        return {b'WAVE': 'wav', b'AVI ': 'avi'}.get(head[8:12])
    if head.startswith(b'FORM') and head[8:12] in (b'AIFF', b'AIFC'):
        return 'aiff'
    if head.startswith(b'OggS'):
        return 'mkv' if b'theora' in head[:200] else 'opus' if b'OpusHead' in head[:200] else 'ogg'
    if head.startswith(b'\x1a\x45\xdf\xa3'):
        return 'webm' if b'webm' in head[:200] else 'mkv'
    if head[4:8] == b'ftyp':
        brand = head[8:12]
        if brand == b'crx ':
            refuse('err_kind_photo', kind='RAW')
        return 'm4a' if brand[:3] in (b'M4A', b'M4B') else 'mov' if brand == b'qt  ' else 'mp4'
    if head[:1] == b'G' and head[188:189] == b'G' and head[376:377] == b'G':
        return 'ts'
    return None


def kind_of(head, end, claimed):
    if not head:
        refuse('err_file_empty')
    if claimed in ('crdownload', 'part', 'download', 'partial'):
        refuse('err_kind_partial')
    if b'%PDF-' in head[:1024]:
        return 'pdf'
    if head.startswith(OLE):
        return ole_kind(head + end, claimed)
    if head.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        return zip_kind(head, end, claimed)
    if head[60:68] == b'BOOKMOBI':
        refuse('err_kind_kindle')
    if head[:4] in (b'II*\0', b'MM\0*') and (claimed in CAMERAS or head[8:10] == b'CR'):
        refuse('err_kind_photo', kind='RAW')
    kind = picture_kind(head) or media_kind(head)
    if kind:
        return kind
    if not head.startswith(b'%!PS') and is_text(head):
        return text_kind(head, end, claimed)
    for mark, code, details in REFUSED:
        if head.startswith(mark):
            refuse(code, **details)
    kind = next((kind for mark, kind in MARKS if head.startswith(mark)), None)
    if kind:
        return kind
    if head[257:262] == b'ustar':
        return 'tar'
    if head[32769:32774] == b'CD001':
        refuse('err_kind_disk')
    return text_kind(head, end, claimed) if is_text(head) else refuse('err_kind_unknown')


def right_name(name, head, end):
    kind = kind_of(head[:START], end[-START:], get_file_extension(name))
    return f'{ENDING.sub("", name) or "file"}.{kind}'


def right_name_of(source, name):
    source.seek(0)
    head = source.read(START)
    source.seek(0, 2)
    source.seek(max(0, source.tell() - START))
    end = source.read(START)
    source.seek(0)
    return right_name(name, head, end)
