import os

from .converter import BaseConverter
from .formats import INPUTS, SPEECH_TARGETS
from . import markdown_doc, speech

WRITERS = {'srt': speech.as_srt, 'vtt': speech.as_vtt, 'txt': speech.as_text}


class SpeechConverter(BaseConverter):
    def convert(self, input_path, output_path, output_format, options=None):
        language = (options or {}).get('speech_language')
        service = speech.SpeechService(lambda **values: self.report_progress(int(values.get('progress', 0))), lambda: self.is_cancelled)
        try:
            found = service.transcribe(input_path, language if language in speech.LANGUAGES else 'auto')
        except speech.SpeechCancelled:
            return None
        if found.get('other'):
            self.note('note_other_language', chosen=language, heard=found['other'])
        title = (options or {}).get('title') or os.path.splitext(os.path.basename(output_path))[0]
        if output_format == 'docx':
            markdown_doc.write_docx(speech.as_markdown(title, found['cues']), output_path)
        else:
            text = speech.as_markdown(title, found['cues']) if output_format == 'md' else WRITERS[output_format](found['cues'])
            with open(output_path, 'w', encoding='utf-8') as handle:
                handle.write(text)
        self.report_progress(100)
        return output_path

    @staticmethod
    def get_supported_input_formats():
        return set(INPUTS['audio'] + INPUTS['video'])

    @staticmethod
    def get_supported_output_formats():
        return {name.split('-', 1)[1] for name in SPEECH_TARGETS}
