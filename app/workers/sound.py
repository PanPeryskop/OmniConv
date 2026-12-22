import json
import os
import sys

RATE = 16000


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def threads():
    return max(2, min(8, (os.cpu_count() or 4) // 2))


def samples_of(path):
    import numpy
    return numpy.fromfile(path, dtype=numpy.int16).astype(numpy.float32) / 32768


def speech_parts(task):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    audio = samples_of(task['audio'])
    options = VadOptions(min_silence_duration_ms=task['pause_ms'], speech_pad_ms=task['pad_ms'], min_speech_duration_ms=150)
    send('parts', parts=[[round(part['start'] / RATE, 3), round(part['end'] / RATE, 3)] for part in get_speech_timestamps(audio, options)])


def speakers(task):
    import sherpa_onnx
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=task['segmentation']), num_threads=threads()),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=task['embedding'], num_threads=threads()),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=task['count'] or -1, threshold=task['threshold']),
    )
    finder = sherpa_onnx.OfflineSpeakerDiarization(config)

    def report(done, total):
        send('progress', share=done / max(1, total))
        return 0

    found = finder.process(samples_of(task['audio']), callback=report).sort_by_start_time()
    send('turns', turns=[[round(turn.start, 2), round(turn.end, 2), turn.speaker] for turn in found])


def voice(task):
    import numpy
    import sherpa_onnx
    names = ('duration_predictor.int8.onnx', 'text_encoder.int8.onnx', 'vector_estimator.int8.onnx', 'vocoder.int8.onnx', 'tts.json', 'unicode_indexer.bin', 'voice.bin')
    model = sherpa_onnx.OfflineTtsSupertonicModelConfig(*(os.path.join(task['folder'], name) for name in names))
    speaker = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(supertonic=model, num_threads=threads())))
    options = sherpa_onnx.GenerationConfig()
    options.sid, options.num_steps, options.speed, options.extra = task['voice'], task['steps'], task['speed'], {'lang': task['language']}
    with open(task['parts'], encoding='utf-8') as handle:
        parts = json.load(handle)
    written, starts = 0, []
    with open(task['output'], 'wb') as output:
        for number, part in enumerate(parts, 1):
            starts.append(round(written / speaker.sample_rate, 3))
            made = numpy.asarray(speaker.generate(part['text'], options).samples, dtype=numpy.float32)
            sound = numpy.concatenate([made, numpy.zeros(int(speaker.sample_rate * part['pause']), dtype=numpy.float32)])
            output.write((numpy.clip(sound, -1, 1) * 32767).astype('<i2').tobytes())
            written += len(sound)
            send('progress', share=number / len(parts))
    send('spoken', rate=speaker.sample_rate, starts=starts, seconds=round(written / speaker.sample_rate, 3))


TASKS = {'speech_parts': speech_parts, 'speakers': speakers, 'voice': voice}


def main():
    task = json.loads(sys.stdin.readline())
    try:
        TASKS[task['task']](task)
        send('done')
    except Exception as error:
        send('error', message=f'{type(error).__name__}: {error}'[:500])
        sys.exit(1)


main()
