import cv2
import numpy

from .sound_models import unbend_model

INPUT = (488, 712)
CLEARER = 1.02


class PageUnbender:
    def __init__(self, service, draft):
        import onnxruntime
        self.service, self.draft = service, draft
        self.session = onnxruntime.InferenceSession(unbend_model.file('grid.onnx'), providers=['CPUExecutionProvider'])
        self.name = self.session.get_inputs()[0].name

    def flat(self, picture):
        small = cv2.resize(picture, INPUT).astype(numpy.float32).transpose(2, 0, 1)[None] / 255
        grid = self.session.run(None, {self.name: small})[0][0].transpose(1, 2, 0)
        height, width = picture.shape[:2]
        rows, columns = grid.shape[:2]
        across, down = numpy.meshgrid(numpy.linspace(0, columns - 1, width, dtype=numpy.float32), numpy.linspace(0, rows - 1, height, dtype=numpy.float32))
        places = (cv2.remap(grid, across, down, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) + 1) / 2 * numpy.float32([width - 1, height - 1])
        return cv2.remap(picture, places.astype(numpy.float32), None, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    def reading(self, picture):
        cv2.imencode('.png', picture)[1].tofile(self.draft)
        return sum(len(text) * score for text, score, _box in self.service.read_boxes(self.draft))

    def most_readable(self, versions, strongly_bent):
        plain, *flat = [self.reading(version) for version in versions]
        best = max(range(len(flat)), key=flat.__getitem__)
        return versions[best + 1] if flat[best] >= plain * (1 if strongly_bent else CLEARER) else versions[0]
