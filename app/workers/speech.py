import json
import os
import sys
from pathlib import Path


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def add_cuda_folders():
    if sys.platform != 'win32':
        return
    for folder in Path(sys.prefix, 'Lib', 'site-packages', 'nvidia').glob('*/bin'):
        os.add_dll_directory(str(folder))
        os.environ['PATH'] = f'{folder}{os.pathsep}{os.environ["PATH"]}'


def attempts(wanted, free_memory):
    if wanted != 'cpu' and free_memory:
        if free_memory >= 7500:
            yield 'cuda', 'float16', 8
        if free_memory >= 4500:
            yield 'cuda', 'int8_float16', 8
        if free_memory >= 2800:
            yield 'cuda', 'int8_float16', 2
    yield 'cpu', 'int8', 4


def run(task, device, compute, batch):
    import numpy
    from faster_whisper import BatchedInferencePipeline, WhisperModel
    audio = numpy.fromfile(task['audio'], dtype=numpy.int16).astype(numpy.float32) / 32768
    model = WhisperModel(task['model'], device=device, compute_type=compute, cpu_threads=max(4, (os.cpu_count() or 8) // 2), local_files_only=True)
    send('loaded', device=device, compute=compute)
    segments, info = BatchedInferencePipeline(model).transcribe(
        audio, batch_size=batch, language=task['language'], hotwords=task['hotwords'], word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={'min_silence_duration_ms': 500},
    )
    send('info', language=info.language, duration=info.duration)
    for segment in segments:
        words = [[round(word.start, 2), round(word.end, 2), word.word] for word in segment.words or ()]
        send('segment', start=round(segment.start, 2), end=round(segment.end, 2), text=segment.text.strip(), words=words, silence=round(segment.no_speech_prob, 3))


def main():
    add_cuda_folders()
    task = json.loads(sys.stdin.readline())
    plans = list(attempts(task['device'], task['free_memory']))
    for number, plan in enumerate(plans):
        try:
            run(task, *plan)
            send('done')
            return
        except Exception as error:
            if number == len(plans) - 1:
                send('error', message=f'{type(error).__name__}: {error}')
                sys.exit(1)
            send('retry', message=f'{type(error).__name__}: {error}'[:300])


if __name__ == '__main__':
    main()
