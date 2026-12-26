import av
import numpy as np

WINDOW = 32 * 1024
SHORT_WINDOW = 6 * 1024
REACH = 256 * 1024
FRAME = 1024
CLIPPED = 2
SURE = 4


class Voice:
    def __init__(self, sound, with_pictures=False):
        self.sound, self.with_pictures = sound, with_pictures
        self.decoder = self.opened()
        self.probe = self.opened()
        self.lost = 0

    def opened(self):
        decoder = av.CodecContext.create('aac', 'r')
        decoder.extradata = self.sound.extradata
        decoder.sample_rate = self.sound.rate
        decoder.layout = self.sound.layout
        return decoder

    def silence(self, size):
        frames = max(1, round(size / (self.sound.frame or 1)))
        self.lost += frames * FRAME
        made = []
        for _number in range(frames):
            frame = av.AudioFrame.from_ndarray(np.zeros((len(av.AudioLayout(self.sound.layout).channels), FRAME), np.float32), 'fltp', self.sound.layout)
            frame.sample_rate = self.sound.rate
            made.append(frame)
        return made

    def count(self, data):
        self.probe.flush_buffers()
        try:
            return len(self.probe.decode(av.Packet(data)))
        except av.FFmpegError:
            self.probe = self.opened()
            return 0

    def exact(self, data, least=1):
        frames = self.count(data)
        return frames >= least and self.count(data[:-CLIPPED]) < frames

    def next_edge(self, data, begin, window, least=1):
        room = min(len(data), begin + window)
        if room == len(data) and self.exact(data[begin:room], least):
            return room
        first = max(begin + 1, room - 2 * self.sound.longest)
        for place in self.candidates(data, first, room)[::-1]:
            if self.exact(data[begin:place], least):
                return int(place)
        return None

    def candidates(self, data, begin, end):
        return begin + np.flatnonzero(np.isin(np.frombuffer(data, np.uint8)[begin:end], list(self.sound.starts)))

    def again(self, data, begin):
        for place in self.candidates(data, begin + 1, min(len(data), begin + REACH)):
            if self.next_edge(data, int(place), SHORT_WINDOW, SURE):
                return int(place)
        return None

    def frames(self, data):
        place = 0
        while place < len(data):
            edge = next((edge for window in (WINDOW, SHORT_WINDOW, 3 * self.sound.longest) if (edge := self.next_edge(data, place, window))), None)
            if edge:
                yield from self.decoder.decode(av.Packet(data[place:edge]))
                place = edge
                continue
            if len(data) - place <= self.sound.longest:
                return
            begin = self.again(data, place)
            self.decoder.flush_buffers()
            if begin is None and self.with_pictures:
                return
            yield from self.silence((begin or len(data)) - place)
            place = begin or len(data)
