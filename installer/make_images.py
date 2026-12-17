import os
import sys

from PIL import Image, ImageDraw, ImageFont

SCALES = (100, 125, 150, 175, 200, 225, 250)
THEMES = {
    'light': {'bg': (255, 255, 255), 'disc': (0, 0, 0), 'mark': (255, 255, 255), 'text': (0, 0, 0), 'sub': (110, 110, 110)},
    'dark': {'bg': (10, 10, 10), 'disc': (255, 255, 255), 'mark': (0, 0, 0), 'text': (255, 255, 255), 'sub': (136, 136, 136)},
}
SUPERSAMPLE = 4


def font(size, bold):
    names = ['seguisb.ttf', 'segoeuib.ttf'] if bold else ['segoeui.ttf']
    folder = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    for name in names:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_mark(draw, cx, cy, diameter, theme):
    r = diameter / 2
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=theme['disc'])
    unit = diameter / 32
    left = cx - r
    top = cy - r
    points = [(left + 10.5 * unit, top + 16.5 * unit), (left + 14.5 * unit, top + 20.5 * unit), (left + 22 * unit, top + 12.5 * unit)]
    width = round(3.2 * unit)
    draw.line(points, fill=theme['mark'], width=width, joint='curve')
    for x, y in (points[0], points[-1]):
        draw.ellipse([x - width / 2, y - width / 2, x + width / 2, y + width / 2], fill=theme['mark'])


def large(width, height, theme):
    s = SUPERSAMPLE
    image = Image.new('RGB', (width * s, height * s), theme['bg'])
    draw = ImageDraw.Draw(image)
    cx = width * s / 2
    diameter = width * s * 0.42
    cy = height * s * 0.40
    draw_mark(draw, cx, cy, diameter, theme)
    title = font(round(width * s * 0.135), True)
    draw.text((cx, cy + diameter * 0.85), 'OmniConv', font=title, fill=theme['text'], anchor='mt')
    return image.resize((width, height), Image.Resampling.LANCZOS)


def small(size, theme):
    s = SUPERSAMPLE
    image = Image.new('RGB', (size * s, size * s), theme['bg'])
    draw_mark(ImageDraw.Draw(image), size * s / 2, size * s / 2, size * s * 0.78, theme)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main(folder):
    os.makedirs(folder, exist_ok=True)
    for name, theme in THEMES.items():
        for scale in SCALES:
            large(round(164 * scale / 100), round(314 * scale / 100), theme).save(os.path.join(folder, f'wizard-{name}-{scale}.bmp'))
            small(round(55 * scale / 100), theme).save(os.path.join(folder, f'small-{name}-{scale}.bmp'))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'build', 'images'))
