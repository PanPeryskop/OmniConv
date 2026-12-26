import os
from pathlib import Path

from ...utils.exceptions import CodedError
from .. import clean_voice, ffmpeg, markdown_doc, silence, slides_video, speakers, speech, subtitles
from ..formats import INPUTS
from ..sound_models import speaker_models
from .core import Step, StepsStopped, choice, register, switch, text

WORKER = Path(__file__).parents[2] / 'workers' / 'sound.py'
MEDIA = tuple(INPUTS['audio'] + INPUTS['video'])
VIDEO = tuple(INPUTS['video'])
TEXT_FORMATS = ('docx', 'txt', 'md', 'srt')
LANGUAGE = choice(*speech.LANGUAGES, kind='language')


def listen(item, language, context):
    service = context.hold(speech.SpeechService(lambda **values: context.report(values.get('progress', 0) / 100)))
    try:
        found = service.transcribe(item.path, language)
    except speech.SpeechCancelled as error:
        raise StepsStopped() from error
    if found.get('other'):
        context.note('note_other_language', file=item.name, chosen=language, heard=found['other'])
    return found, service.segments


def cut(item, options, context):
    return [silence.cut_silence(item, options, context, WORKER)]


def clean(item, options, context):
    return [clean_voice.clean_voice(item, options, context)]


def slides(item, options, context):
    info = ffmpeg.probe(item.path)
    if not info['video']:
        raise CodedError('err_slides_no_picture', 'This file has no picture', name=item.name)
    with_text = options['speech'] and bool(info['audio'])
    with context.part(0, 0.4 if with_text else 0.8) as part:
        means, spreads, edits = slides_video.tile_table(item.path, info['duration'], part.report, context.stopped)
    context.check()
    found = slides_video.with_edits(slides_video.find_slides(means, spreads), edits)
    if not found:
        raise CodedError('err_slides_none', 'No slides were found', name=item.name)
    for slide, following in zip(found, [*found[1:], None]):
        slide['end'] = following['start'] if following else info['duration']
    cues = []
    if with_text:
        with context.part(0.4, 0.45):
            try:
                cues = listen(item, options['language'], context)[0]['cues']
            except speech.SpeechError as error:
                if error.code != 'err_speech_none':
                    raise
    pictures, shown = [], []
    for number, slide in enumerate(found):
        context.check()
        path = context.target(f'slide_{number}.jpg')
        if slides_video.picture_at(item.path, slide['picture'], path):
            pictures.append(path)
            shown.append(slide)
        elif shown:
            shown[-1]['end'] = slide['end']
        context.report(0.85 + 0.1 * (number + 1) / len(found))
    if not shown:
        raise CodedError('err_slides_none', 'No slides were found', name=item.name)
    shown[0]['start'] = found[0]['start']
    made = context.product(item, 'pdf', 'slides')
    slides_video.write_slides(made.path, shown, cues, pictures, context.stopped)
    context.check()
    return [made]


def add_subtitles(item, options, context):
    info = ffmpeg.probe(item.path)
    form = options['form'] if info['video'] else 'srt'
    translating = options['target'] != 'same'
    with context.part(0, 0.45):
        found = listen(item, options['language'], context)[0]
    cues, language = found['cues'], found['language']
    if translating and options['target'] != language:
        translator = context.hold(subtitles.SubtitleTranslator())
        with context.part(0.45, 0.3) as part:
            cues, missed = translator.translate(cues, options['target'], part.report)
        context.note('note_subtitles_missed', missed)
        language = options['target']
    text_file = context.product(item, 'srt', 'subtitles')
    subtitles.write_srt(cues, text_file.path)
    if form == 'srt':
        return [text_file]
    made = context.product(item, 'mp4' if form == 'burned' or item.extension not in subtitles.SOFT_CODECS else item.extension, 'subtitles')
    with context.part(0.75, 0.25) as part:
        if form == 'burned':
            finished = subtitles.burn(item.path, text_file.path, made.path, silence.video_encoder(), info['duration'], part.report, context.stopped)
        else:
            if item.extension not in subtitles.SOFT_CODECS:
                made = context.product(item, 'mkv', 'subtitles')
            finished = subtitles.attach(item.path, text_file.path, made.path, language, info['duration'], part.report, context.stopped)
    if not finished:
        raise StepsStopped()
    return [made]


def write_text(cues, names, title, target):
    kind = target.rsplit('.', 1)[1]
    if names:
        texts = {'txt': lambda: speakers.as_text(cues, names), 'srt': lambda: speakers.as_srt(cues, names)}
        markdown = speakers.as_markdown(title, cues, names)
    else:
        texts = {'txt': lambda: speech.as_text(cues), 'srt': lambda: speech.as_srt(cues)}
        markdown = speech.as_markdown(title, cues)
    if kind == 'docx':
        markdown_doc.write_docx(markdown, target)
        return
    with open(target, 'w', encoding='utf-8') as handle:
        handle.write(texts[kind]() if kind in texts else markdown)


def transcript(item, options, context):
    people = options['people']
    with context.part(0, 0.6 if people else 1):
        found, segments = listen(item, options['language'], context)
    cues, names = found['cues'], None
    if people:
        sound = context.target('voice.raw')
        silence.voice_track(item.path, sound, found['duration'], lambda _share: None, context.stopped)
        with context.part(0.6, 0.4) as part:
            turns = context.worker(WORKER, {
                'task': 'speakers', 'audio': sound, 'segmentation': speaker_models.file('model.onnx'), 'embedding': speaker_models.file('embedding.onnx'),
                'count': int(options['count']) if options['count'].isdigit() else 0, 'threshold': speakers.THRESHOLD,
            }, part.report)['turns']
        os.remove(sound)
        cues = speakers.cues_with_speakers(segments, turns)
        names = speakers.names_for(cues, options['names'], context.language)
        context.note('note_speakers', len(names))
    made = context.product(item, options['format'], 'transcript')
    write_text(cues, names, item.stem, made.path)
    return [made]


register(
    Step('transcript', 'recording', MEDIA, transcript, 'Writes down what is said in a recording or film. Can mark who speaks.', {
        'language': LANGUAGE, 'format': choice(*TEXT_FORMATS), 'people': switch(),
        'count': choice('auto', '2', '3', '4', '5', '6', '8', when={'people': True}), 'names': text(when={'people': True}),
    }, needs=lambda options: ('speech', 'speakers') if options['people'] else ('speech',), gives=lambda _extension, options: options['format']),
    Step('silence', 'recording', MEDIA, cut, 'Cuts long pauses and silence out of a recording or film.', {'pause': choice('short', 'normal', 'long', default='normal')},
         gives=lambda extension, _options: 'mp4' if extension in VIDEO else extension if extension in silence.KEPT_SOUND else 'mp3'),
    Step('clean', 'recording', MEDIA, clean, 'Reduces noise, hum and echo in the speech of a recording or film and evens its loudness.', {'strength': choice(*clean_voice.LIMITS)},
         needs=lambda _options: ('clean',), gives=lambda extension, _options: clean_voice.result_type(extension, extension in VIDEO)),
    Step('subtitles', 'recording', MEDIA, add_subtitles, 'Adds subtitles to a film, also translated into another language, or gives an SRT file.', {
        'target': choice(*subtitles.TARGETS, kind='language'), 'form': choice('burned', 'track', 'srt'), 'language': LANGUAGE,
    }, needs=lambda options: ('speech',) if options['target'] == 'same' else ('speech', 'model'),
        gives=lambda extension, options: 'srt' if options['form'] == 'srt' or extension not in VIDEO else 'mp4' if options['form'] == 'burned' else extension if extension in subtitles.SOFT_CODECS else 'mkv'),
    Step('slides', 'recording', VIDEO, slides, 'Makes a PDF with the slides shown in a film of a lecture and the words said under each slide.', {'speech': switch(True), 'language': {**LANGUAGE, 'when': {'speech': True}}},
         needs=lambda options: ('speech',) if options['speech'] else (), gives=lambda _extension, _options: 'pdf'),
)
