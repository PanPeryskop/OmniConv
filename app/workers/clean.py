import json
import os
import sys
import threading

import numpy

RATE = 48000
VOICE_RATE = 16000
FRAME = RATE // 50
BLOCK = RATE // 2
LEAD = RATE * 5
DELAY = 1920
SEAM = RATE // 20
SHORTEST_PART = RATE * 60
SAMPLE_SECONDS = 15
VOICE_BLOCK = VOICE_RATE * 300
WINDOW = 25
MOSTLY = 0.6
MUCH_QUIETER = 15
OPPOSITE = -0.5
QUIETEST = 1e-9


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def threads():
    return max(1, min(4, (os.cpu_count() or 4) // 2))


class Sound:
    def __init__(self, path, channels):
        self.path, self.channels = path, channels
        self.length = os.path.getsize(path) // (2 * channels)
        self.weights = numpy.full(channels, 1 / channels, numpy.float32)

    def read(self, start, count):
        found = numpy.fromfile(self.path, dtype='<i2', count=max(0, min(count, self.length - start)) * self.channels, offset=start * self.channels * 2)
        return found.astype(numpy.float32).reshape(-1, self.channels) / 32768

    def mono(self, block):
        return block @ self.weights

    def blocks(self, size=RATE * 30):
        for start in range(0, self.length, size):
            yield self.read(start, size)

    def choose_weights(self):
        if self.channels == 1:
            return
        products = sum((block.T @ block for block in self.blocks()), numpy.zeros((2, 2)))
        both = numpy.sqrt(products[0, 0] * products[1, 1])
        if both == 0 or products[0, 1] / both < OPPOSITE:
            self.weights = numpy.eye(2, dtype=numpy.float32)[int(products[1, 1] > products[0, 0])]


def powers(sound):
    frames = len(sound) // FRAME
    return numpy.mean(sound[:frames * FRAME].reshape(-1, FRAME) ** 2, axis=1)


def decibels(power):
    return float(10 * numpy.log10(max(float(power), 1e-12)))


def speech_parts(path):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    options, parts = VadOptions(threshold=0.35, min_silence_duration_ms=300, speech_pad_ms=60, min_speech_duration_ms=150), []
    for start in range(0, os.path.getsize(path) // 2, VOICE_BLOCK):
        sound = numpy.fromfile(path, dtype='<i2', count=VOICE_BLOCK, offset=start * 2).astype(numpy.float32) / 32768
        parts += [((start + part['start']) / VOICE_RATE, (start + part['end']) / VOICE_RATE) for part in get_speech_timestamps(sound, options)]
    return parts


def in_speech(parts, frames):
    spoken = numpy.zeros(frames, bool)
    for start, end in parts:
        spoken[int(start * RATE / FRAME):int(end * RATE / FRAME)] = True
    return spoken


def loudness(power, spoken):
    heard = power[spoken]
    if not len(heard):
        return -120.0
    return decibels(numpy.mean(heard[heard >= numpy.mean(heard) / 10]))


def windows(power):
    size = len(power) // WINDOW * WINDOW
    return power[:size].reshape(-1, WINDOW)


def most_removed(power, change, spoken):
    heard = windows(spoken[:len(power)]).mean(axis=1) > MOSTLY
    if not heard.any():
        return 0.0
    shares = windows(change).mean(axis=1)[heard] / numpy.maximum(windows(power).mean(axis=1)[heard], QUIETEST)
    return decibels(numpy.percentile(shares, 80))


def busiest(spoken):
    size = SAMPLE_SECONDS * RATE // FRAME
    if len(spoken) <= size:
        return 0
    known = numpy.concatenate([[0], numpy.cumsum(spoken)])
    return int(numpy.argmax(known[size:] - known[:-size])) * FRAME


class Cleaner:
    def __init__(self, model):
        import sherpa_onnx
        part = sherpa_onnx.OfflineSpeechDenoiserDpdfNetModelConfig(model=model)
        self.work = sherpa_onnx.OnlineSpeechDenoiser(sherpa_onnx.OnlineSpeechDenoiserConfig(model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(dpdfnet=part, num_threads=1)))
        self.late = DELAY

    def on_time(self, made):
        sound = numpy.asarray(made.samples, numpy.float32)
        passed = min(self.late, len(sound))
        self.late -= passed
        return sound[passed:]

    def run(self, sound):
        return self.on_time(self.work.run(sound, RATE))

    def flush(self):
        return numpy.concatenate([self.run(numpy.zeros(DELAY, numpy.float32)), self.on_time(self.work.flush())])


def cleaned(sound, model, start, end):
    cleaner = Cleaner(model)
    at = max(0, start - LEAD)
    skip, waiting = start - at, numpy.zeros((0, sound.channels), numpy.float32)
    while at < end or len(waiting):
        block = sound.read(at, min(BLOCK, end - at)) if at < end else waiting[:0]
        at += BLOCK
        waiting = numpy.concatenate([waiting, block])
        made = cleaner.run(sound.mono(block)) if len(block) else cleaner.flush()
        if not len(block):
            made = numpy.pad(made[:len(waiting)], (0, max(0, len(waiting) - len(made))))
        original, waiting = waiting[:len(made)], waiting[len(made):]
        passed = min(skip, len(made))
        skip -= passed
        yield original[passed:], made[passed:]


def write(handle, sound):
    handle.write((numpy.clip(sound, -1, 1) * 32767).round().astype('<i2').tobytes())


def look(task):
    sound = Sound(task['audio'], task['channels'])
    sound.choose_weights()
    power = numpy.concatenate([powers(sound.mono(block)) for block in sound.blocks()] or [numpy.zeros(0)])
    parts = speech_parts(task['voice'])
    spoken = in_speech(parts, len(power))
    start = busiest(spoken)
    end = min(sound.length, start + SAMPLE_SECONDS * RATE)
    removed = 0.0
    if spoken.any():
        pairs = [(sound.mono(original), made) for original, made in cleaned(sound, task['model'], start, end)]
        before, after = (numpy.concatenate(side) for side in zip(*pairs))
        removed = most_removed(powers(before), powers(before - after), spoken[start // FRAME:])
    floor = decibels(numpy.percentile(numpy.maximum(power, QUIETEST), 10)) if len(power) else -120.0
    spoken_seconds, heard = (round(float(side.sum()) * FRAME / RATE, 2) for side in (spoken, spoken[start // FRAME:end // FRAME]))
    send(
        'look', spoken=spoken_seconds, heard=heard, level=round(loudness(power, spoken), 2), floor=round(floor, 2),
        removed=round(removed, 2), start=start, end=end, weights=sound.weights.tolist(), parts=[[round(start, 2), round(end, 2)] for start, end in parts],
    )


def quieter_share(before, after, spoken):
    heard = windows(spoken).mean(axis=1) > MOSTLY
    if not heard.any():
        return 0.0
    loud_before, loud_after = (windows(side).max(axis=1)[heard] for side in (before, after))
    return float(numpy.mean(loud_after < loud_before * 10 ** (-MUCH_QUIETER / 10)))


def clean(task):
    sound = Sound(task['audio'], task['channels'])
    sound.weights = numpy.array(task['weights'], numpy.float32)
    first, last = task.get('start', 0), task.get('end', sound.length)
    length, kept = last - first, 10 ** (-task['limit'] / 20)
    count = max(1, min(threads(), length // SHORTEST_PART))
    edges = [first + length * number // count // FRAME * FRAME for number in range(count)] + [last]
    frames = length // FRAME + 1
    before, after, mixed = (numpy.zeros(frames, numpy.float32) for _ in range(3))
    tails, troubles, done, lock = {}, [], [0], threading.Lock()
    with open(task['output'], 'wb') as output:
        output.truncate(length * sound.channels * 2)

    def one(number):
        begin, end = edges[number], edges[number + 1]
        at, reach = begin, min(last, end + SEAM) if number + 1 < count else end
        rest, tail = numpy.zeros((0, 3), numpy.float32), []
        with open(task['output'], 'r+b') as output:
            output.seek((begin - first) * sound.channels * 2)
            for original, made in cleaned(sound, task['model'], begin, reach):
                if troubles:
                    return
                result = kept * original + (1 - kept) * made[:, None]
                inside = max(0, min(len(result), end - at))
                write(output, result[:inside])
                if inside < len(result):
                    tail.append(result[inside:].copy())
                place = (at - len(rest) - first) // FRAME
                rest = numpy.concatenate([rest, numpy.stack([sound.mono(original[:inside]), made[:inside], sound.mono(result[:inside])], axis=1)])
                whole = len(rest) // FRAME
                for side, target in enumerate((before, after, mixed)):
                    target[place:place + whole] = powers(rest[:, side])
                rest = rest[whole * FRAME:]
                at += len(result)
                with lock:
                    done[0] += inside
                    send('progress', share=done[0] / max(1, length))
        tails[number] = numpy.concatenate(tail) if tail else numpy.zeros((0, sound.channels), numpy.float32)

    def guarded(number):
        try:
            one(number)
        except Exception as error:
            troubles.append(error)

    workers = [threading.Thread(target=guarded, args=(number,)) for number in range(count)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    if troubles:
        raise troubles[0]
    with open(task['output'], 'r+b') as output:
        for number in range(count - 1):
            tail, place = tails[number], (edges[number + 1] - first) * sound.channels * 2
            output.seek(place)
            head = numpy.frombuffer(output.read(tail.size * 2), '<i2').astype(numpy.float32).reshape(-1, sound.channels) / 32768
            ramp = numpy.linspace(0, 1, len(head), dtype=numpy.float32)[:, None]
            output.seek(place)
            write(output, tail[:len(head)] * (1 - ramp) + head * ramp)
    spoken = in_speech([(max(0, start - first / RATE), end - first / RATE) for start, end in task['parts'] if end * RATE > first], frames)
    send('cleaned', level=round(loudness(mixed, spoken), 2), quieter=round(quieter_share(before, after, spoken), 4), samples=length)


TASKS = {'look': look, 'clean': clean}


def main():
    task = json.loads(sys.stdin.readline())
    try:
        TASKS[task['task']](task)
        send('done')
    except Exception as error:
        send('error', message=f'{type(error).__name__}: {error}'[:500])
        sys.exit(1)


if __name__ == '__main__':
    main()
