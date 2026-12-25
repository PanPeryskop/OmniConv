import json
import sys

from speech import add_cuda_folders, attempts, is_quiet, loudness, send


def load(task):
    import numpy
    from faster_whisper import WhisperModel
    plans = list(attempts(task['device'], task['free_memory']))
    for number, (device, compute, _batch) in enumerate(plans):
        try:
            model = WhisperModel(task['model'], device=device, compute_type=compute, local_files_only=True)
            list(model.transcribe(numpy.zeros(16000, dtype=numpy.float32), language='en')[0])
            send('loaded', device=device)
            return model
        except Exception as error:
            if number == len(plans) - 1:
                raise
            send('retry', message=f'{type(error).__name__}: {error}'[:300])


def listen(model, task):
    import numpy
    with open(task['audio'], 'rb') as handle:
        handle.seek(int(task['begin'] * 16000) * 2)
        sound = numpy.frombuffer(handle.read(int((task['end'] - task['begin']) * 16000) * 2), dtype=numpy.int16).astype(numpy.float32) / 32768
    segments, info = model.transcribe(
        sound, language=task['language'], initial_prompt=task['before'] or None, beam_size=5, condition_on_previous_text=False,
        vad_filter=True, vad_parameters={'min_silence_duration_ms': 500},
    )
    loud = loudness(sound)
    found = [{
        'start': round(task['begin'] + segment.start, 2), 'end': round(task['begin'] + segment.end, 2), 'text': segment.text.strip(), 'silence': round(segment.no_speech_prob, 3),
        'confidence': round(segment.avg_logprob, 3), 'quiet': is_quiet(sound, loud, segment.start, segment.end),
    } for segment in segments]
    send('heard', segments=found, language=info.language)


def main():
    add_cuda_folders()
    try:
        model = load(json.loads(sys.stdin.readline()))
        for line in sys.stdin:
            listen(model, json.loads(line))
    except Exception as error:
        send('error', message=f'{type(error).__name__}: {error}')
        sys.exit(1)


if __name__ == '__main__':
    main()
