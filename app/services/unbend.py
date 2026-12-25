import cv2
import numpy

from .sound_models import unbend_model

INPUT = (488, 712)


class PageUnbender:
    def __init__(self):
        import onnxruntime
        self.session = onnxruntime.InferenceSession(unbend_model.file('grid.onnx'), providers=['CPUExecutionProvider'])
        self.name = self.session.get_inputs()[0].name

    def flat(self, picture):
        small = cv2.resize(picture, INPUT).astype(numpy.float32).transpose(2, 0, 1)[None] / 255
        grid = self.session.run(None, {self.name: small})[0][0].transpose(1, 2, 0)
        height, width = picture.shape[:2]
        grid = (cv2.resize(grid, (width, height), interpolation=cv2.INTER_LINEAR) + 1) / 2 * numpy.float32([width - 1, height - 1])
        return cv2.remap(picture, grid.astype(numpy.float32), None, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
