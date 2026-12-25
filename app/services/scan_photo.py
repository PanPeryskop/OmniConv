import cv2
import numpy

from .image import flatten, open_upright

WORK = 720
MIN_AREA = 0.18
LONG_SIDE = 3500
STRIPS = 20
BENT, STRONGLY_BENT, STRAIGHTER = 0.08, 1.2, 0.75
A4 = 297 / 210


def load(path):
    return cv2.cvtColor(numpy.array(flatten(open_upright(path)).convert('RGB')), cv2.COLOR_RGB2BGR)


def ordered(points):
    points = numpy.array(points, dtype=numpy.float32).reshape(4, 2)
    total, gap = points.sum(axis=1), numpy.diff(points, axis=1).ravel()
    return numpy.array([points[total.argmin()], points[gap.argmin()], points[total.argmax()], points[gap.argmax()]], dtype=numpy.float32)


def sound_shape(corners, area):
    if len({tuple(point) for point in corners.tolist()}) < 4 or cv2.contourArea(corners) < area * MIN_AREA:
        return False
    for index in range(4):
        before, here, after = corners[index - 1], corners[index], corners[(index + 1) % 4]
        one, two = before - here, after - here
        cosine = float(one @ two / (numpy.linalg.norm(one) * numpy.linalg.norm(two) + 1e-6))
        if abs(cosine) > 0.6:
            return False
    return True


def corner_candidates(small):
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    smooth = cv2.bilateralFilter(small, 9, 60, 60)
    brush = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closing = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    _, bright = cv2.threshold(cv2.GaussianBlur(lab[:, :, 0], (7, 7), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    yield cv2.morphologyEx(bright, cv2.MORPH_CLOSE, closing)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_BGR2HSV)
    pale = cv2.inRange(hsv, (0, 0, 120), (180, 70, 255))
    yield cv2.morphologyEx(pale, cv2.MORPH_CLOSE, closing)
    for low, high in ((30, 90), (60, 180)):
        edges = numpy.zeros(small.shape[:2], dtype=numpy.uint8)
        for channel in cv2.split(smooth):
            edges |= cv2.Canny(channel, low, high)
        yield cv2.dilate(edges, brush, iterations=2)


def contrast_along(gray, corners):
    center = corners.mean(axis=0)
    values = []
    for index in range(4):
        start, end = corners[index], corners[(index + 1) % 4]
        for share in numpy.linspace(0.1, 0.9, 17):
            point = start + (end - start) * share
            inward = (center - point) / (numpy.linalg.norm(center - point) + 1e-6)
            inside, outside = point + inward * 9, point - inward * 9
            if not all(0 <= spot[0] < gray.shape[1] and 0 <= spot[1] < gray.shape[0] for spot in (inside, outside)):
                continue
            values.append(float(gray[int(inside[1]), int(inside[0])]) - float(gray[int(outside[1]), int(outside[0])]))
    return float((numpy.array(values) > 12).mean()) if len(values) > 20 else 0.0


def find_corners(picture):
    scale = WORK / max(picture.shape[:2])
    small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    area = small.shape[0] * small.shape[1]
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    best, score = None, 0.0
    for mask in corner_candidates(small):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:4]:
            hull = cv2.convexHull(contour)
            if cv2.contourArea(hull) < area * MIN_AREA:
                break
            for tolerance in (0.015, 0.02, 0.03, 0.045, 0.06):
                shape = cv2.approxPolyDP(hull, tolerance * cv2.arcLength(hull, True), True)
                if len(shape) == 4:
                    corners = ordered(shape)
                    if sound_shape(corners, area):
                        quality = contrast_along(gray, corners) * (0.6 + 0.4 * cv2.contourArea(corners) / area)
                        if quality > score:
                            best, score = corners, quality
                    break
    return best / scale if best is not None and score >= 0.35 else None


def straightened(picture, corners):
    top_left, top_right, bottom_right, bottom_left = corners
    width = max(numpy.linalg.norm(top_right - top_left), numpy.linalg.norm(bottom_right - bottom_left))
    height = max(numpy.linalg.norm(bottom_left - top_left), numpy.linalg.norm(bottom_right - top_right))
    ratio = height / max(1.0, width)
    if 1.2 < ratio < 1.65:
        height = width * A4
    elif 1.2 < 1 / max(ratio, 0.01) < 1.65:
        width = height * A4
    shrink = min(1.0, LONG_SIDE / max(width, height))
    width, height = int(width * shrink), int(height * shrink)
    target = numpy.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=numpy.float32)
    return cv2.warpPerspective(picture, cv2.getPerspectiveTransform(corners.astype(numpy.float32), target), (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def paper_light(channel):
    side = max(15, max(channel.shape) // 60 | 1)
    small = cv2.resize(channel, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    size = max(7, side // 4 | 1)
    light = cv2.dilate(small, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    light = cv2.medianBlur(light, min(255, max(3, size * 2 + 1)))
    light = cv2.GaussianBlur(light, (0, 0), size)
    return cv2.resize(light, (channel.shape[1], channel.shape[0]), interpolation=cv2.INTER_CUBIC)


def without_shadows(picture):
    channels = [cv2.divide(channel, numpy.maximum(paper_light(channel), 1), scale=250) for channel in cv2.split(picture)]
    clean = cv2.merge(channels).astype(numpy.float32)
    return numpy.clip((clean - 25) * 255 / (238 - 25), 0, 255).astype(numpy.uint8)


def black_and_white(picture):
    gray = cv2.GaussianBlur(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    size = max(31, max(gray.shape) // 45 | 1)
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, size, 14)


def ink_of(picture):
    gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
    scale = 1000 / max(gray.shape)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def waviness(picture):
    ink = ink_of(picture)
    used = numpy.flatnonzero(ink.any(axis=0))
    if len(used) < STRIPS * 4:
        return 0.0
    rows = [cv2.GaussianBlur(strip.sum(axis=1).astype(numpy.float32)[:, None], (1, 7), 0.01, sigmaY=1.5)[:, 0] for strip in numpy.array_split(ink[:, used[0]:used[-1] + 1], STRIPS, axis=1)]
    rows = [row - row.mean() for row in rows]
    moves, weights = [], []
    for one, two in zip(rows, rows[1:]):
        likeness = [float((one[8:-8] * numpy.roll(two, move)[8:-8]).sum()) for move in range(-6, 7)]
        moves.append(abs(int(numpy.argmax(likeness)) - 6))
        weights.append(max(0.0, *likeness) ** 0.5 + 1e-6)
    return float(numpy.average(moves, weights=weights))


def lean(picture):
    ink = ink_of(picture)
    if not 0.002 < (ink > 0).mean() < 0.35:
        return 0.0
    height, width = ink.shape

    def sharpness(angle):
        turned = cv2.warpAffine(ink, cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1), (width, height), flags=cv2.INTER_NEAREST)
        rows = turned.sum(axis=1).astype(numpy.float64)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    rough = max(numpy.arange(-6, 6.1, 0.5), key=sharpness)
    fine = max(numpy.arange(rough - 0.5, rough + 0.51, 0.1), key=sharpness)
    return float(fine) if sharpness(fine) > sharpness(0) * 1.08 else 0.0


def turned(picture, angle):
    height, width = picture.shape[:2]
    return cv2.warpAffine(picture, cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1), (width, height), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def desk_edge(strips):
    dirty = [index for index, strip in enumerate(strips) if (strip.min(axis=2) < 225).mean() > 0.35]
    return dirty[-1] + 1 if dirty else 0


def desk_margins(picture):
    height, width = picture.shape[:2]
    step, count = max(2, round(min(height, width) * 0.003)), 12
    top = desk_edge([picture[at * step:(at + 1) * step] for at in range(count)])
    bottom = desk_edge([picture[height - (at + 1) * step:height - at * step] for at in range(count)])
    left = desk_edge([picture[:, at * step:(at + 1) * step] for at in range(count)])
    right = desk_edge([picture[:, width - (at + 1) * step:width - at * step] for at in range(count)])
    return top * step, height - bottom * step, left * step, width - right * step


def shift(across, down):
    return numpy.array([[1, 0, across], [0, 1, down], [0, 0, 1]], dtype=numpy.float64)


def flattened(picture, corners):
    page = straightened(picture, corners)
    height, width = page.shape[:2]
    target = numpy.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=numpy.float32)
    return page, cv2.getPerspectiveTransform(target, corners.astype(numpy.float32))


def levelled(picture, matrix):
    angle = lean(picture)
    if abs(angle) < 0.2:
        return picture, matrix
    height, width = picture.shape[:2]
    back = numpy.vstack([cv2.getRotationMatrix2D((width / 2, height / 2), -angle, 1), [0, 0, 1]])
    return turned(picture, angle), matrix @ back


def cleaned(picture, corners):
    page, matrix = flattened(picture, corners)
    clean = without_shadows(page)
    top, bottom, left, right = desk_margins(clean)
    return levelled(clean[top:bottom, left:right], matrix @ shift(left, top))


def tidy(page, found):
    clean = without_shadows(page)
    if found:
        top, bottom, left, right = desk_margins(clean)
        clean = clean[top:bottom, left:right]
    return levelled(clean, shift(0, 0))[0]


def unbent_versions(page, found, unbender):
    clean = tidy(page, found)
    before = waviness(clean)
    if before < BENT:
        return [clean]
    once = unbender.flat(page)
    flat = [tidy(version, found) for version in (once, unbender.flat(once))]
    return [clean, *(version for version in flat if waviness(version) < before * STRAIGHTER)]


def in_look(picture, look):
    if look == 'gray':
        return cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
    return black_and_white(picture) if look == 'bw' else picture


def unbent_versions(page, found, unbender):
    clean = tidy(page, found)
    before = waviness(clean)
    if before < BENT:
        return [clean]
    once = unbender.flat(page)
    flat = [tidy(version, found) for version in (once, unbender.flat(once))]
    return [clean, *(version for version in flat if waviness(version) < before * STRAIGHTER)]


def in_look(picture, look):
    if look == 'gray':
        return cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
    return black_and_white(picture) if look == 'bw' else picture


def scan(path, look='color', unbender=None):
    picture = load(path)
    corners = find_corners(picture)
    found = corners is not None
    page = straightened(picture, corners if found else ordered([[0, 0], [picture.shape[1] - 1, 0], [picture.shape[1] - 1, picture.shape[0] - 1], [0, picture.shape[0] - 1]]))
    versions = [in_look(version, look) for version in (unbent_versions(page, found, unbender) if unbender else [tidy(page, found)])]
    return unbender.most_readable(versions, waviness(versions[0]) >= STRONGLY_BENT) if len(versions) > 1 else versions[0], found


def save(picture, path, look='color'):
    data = cv2.imencode('.png' if look == 'bw' else '.jpg', picture, [] if look == 'bw' else [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
    with open(path, 'wb') as handle:
        handle.write(data)
