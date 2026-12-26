import base64
import io
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy
from PIL import Image, ImageCms, ImageDraw

from app.services import machine
from app.services.photo import background, erase, ink, pictures, work
from app.services.sound_models import SOUND_PACKS
from app.services.steps import Item, checked_steps, expected_types, run_steps
from app.utils.exceptions import CodedError
from tests import other_browser
from tests.fakes import fake_photo
from tests.test_steps import StepsCase

GREEN = (60, 140, 70)
RED = (210, 40, 40)
BALL = (300, 150, 500, 350)


def noisy(size=(800, 500), color=GREEN, ball=BALL):
    pixels = numpy.random.default_rng(3).integers(-9, 9, (size[1], size[0], 3)) + numpy.int16(color)
    image = Image.fromarray(pixels.clip(0, 255).astype(numpy.uint8))
    if ball:
        ImageDraw.Draw(image).ellipse(ball, fill=RED)
    return image


def data_of(image, kind='PNG', **saving):
    buffer = io.BytesIO()
    image.save(buffer, kind, **saving)
    return buffer.getvalue()


def png_of(marks):
    return base64.b64encode(data_of(Image.fromarray(marks))).decode()


def pixels_of(data):
    return numpy.asarray(Image.open(io.BytesIO(data)))


def signature(shadow=0.0, lines=False, ink_color=(25, 45, 140), writing=True):
    image = Image.new('RGB', (1200, 800), (238, 234, 224))
    draw = ImageDraw.Draw(image)
    if lines:
        for row in range(40, 800, 60):
            draw.line((0, row, 1200, row), fill=(200, 215, 232), width=2)
    if writing:
        draw.line([(300, 400), (380, 300), (430, 460), (520, 320), (600, 430), (860, 380)], fill=ink_color, width=9, joint='curve')
    shade = numpy.linspace(1, 1 - shadow, 1200)[None, :, None]
    return Image.fromarray((numpy.asarray(image) * shade + numpy.random.default_rng(1).normal(0, 3, (800, 1200, 3))).clip(0, 255).astype(numpy.uint8))


class PictureTest(unittest.TestCase):
    def photo(self, image):
        photo = pictures.Photo.__new__(pictures.Photo)
        pixels = numpy.asarray(image)
        photo.colors, photo.alpha, photo.profile, photo.exif = pixels[:, :, :3], pixels[:, :, 3] if pixels.shape[2] == 4 else None, None, None
        return photo

    def mask(self, size=(800, 500), ball=BALL):
        image = Image.new('L', size)
        ImageDraw.Draw(image).ellipse(ball, fill=255)
        return numpy.asarray(image.resize((1024, 1024), Image.Resampling.BILINEAR)).astype(numpy.float32) / 255

    def test_strips_give_the_same_picture_as_the_whole(self):
        photo = self.photo(noisy((700, 1300), ball=(200, 400, 500, 900)))
        mask = self.mask((700, 1300), (200, 400, 500, 900))
        whole = background.cut_out(photo, mask)
        with mock.patch.object(background, 'STRIP', 97):
            strips = background.cut_out(photo, mask)
        self.assertLessEqual(numpy.abs(whole.astype(int) - strips).max(), 1)

    def test_the_kept_part_is_untouched_and_the_removed_part_is_gone_for_good(self):
        photo = self.photo(noisy())
        made = background.cut_out(photo, self.mask())
        kept, gone = made[:, :, 3] == 255, made[:, :, 3] == 0
        self.assertTrue(numpy.array_equal(made[:, :, :3][kept], photo.colors[kept]))
        self.assertEqual(made[gone].max(), 0)
        self.assertAlmostEqual(kept.mean(), numpy.pi * 100 * 100 / (800 * 500), delta=0.01)

    def test_edges_do_not_carry_the_old_background(self):
        image = noisy((800, 500))
        smooth = image.resize((1600, 1000), Image.Resampling.LANCZOS).resize((800, 500), Image.Resampling.BOX)
        made = background.cut_out(self.photo(smooth), self.mask(), (255, 255, 255))
        rim = self.mask()
        rim = numpy.asarray(Image.fromarray((rim * 255).astype(numpy.uint8)).resize((800, 500)))
        edge = (rim > 30) & (rim < 225)
        greener = made[:, :, 1].astype(int) - numpy.maximum(made[:, :, 0], made[:, :, 2])
        self.assertLess(greener[edge].max(), 25)

    def test_the_brush_wins_over_the_model(self):
        marks = numpy.full((500, 800), 128, numpy.uint8)
        marks[20:80, 20:80], marks[230:270, 380:420] = 255, 0
        made = background.cut_out(self.photo(noisy()), self.mask(), by_hand=marks)
        self.assertEqual((made[30:70, 30:70, 3].min(), made[235:265, 385:415, 3].max()), (255, 0))

    def test_an_unclear_picture_is_called_unclear(self):
        circle = self.mask()
        self.assertEqual([background.verdict(mask) for mask in (circle, circle * 0, circle * 0 + 1, circle * 0.6)], ['clear', 'nothing', 'whole', 'unsure'])

    def test_transparent_places_of_the_original_stay_transparent(self):
        image = noisy().convert('RGBA')
        image.paste((0, 0, 0, 0), (0, 0, 400, 500))
        self.assertEqual(background.cut_out(self.photo(image), self.mask())[:, :400, 3].max(), 0)


class EraseTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(erase, 'session', lambda _model: fake_photo.FakeFiller()))

    def test_only_marked_pixels_change(self):
        for size, box in (((800, 500), (300, 150, 500, 350)), ((3000, 700), (100, 200, 2900, 400)), ((300, 200), (100, 50, 200, 150)), ((5000, 200), (0, 0, 40, 200))):
            with self.subTest(size=size):
                before = numpy.asarray(noisy(size, ball=box)).copy()
                marks = numpy.zeros(pictures.work_size(size)[::-1], numpy.uint8)
                scale = marks.shape[1] / size[0]
                marks[int(box[1] * scale):int(numpy.ceil(box[3] * scale)), int(box[0] * scale):int(numpy.ceil(box[2] * scale))] = 255
                after = before.copy()
                patches, _soft = erase.erase(after, marks, 'erase')
                outside = numpy.ones(size[::-1], bool)
                outside[max(0, box[1] - 4):box[3] + 4, max(0, box[0] - 4):box[2] + 4] = False
                self.assertTrue(numpy.array_equal(before[outside], after[outside]))
                laid = before.copy()
                for left, top, patch in patches:
                    erase.lay(laid, patch, left, top)
                self.assertTrue(numpy.array_equal(laid, after))
                middle = after[(box[1] + box[3]) // 2, (box[0] + box[2]) // 2].astype(int)
                self.assertLess(numpy.abs(middle - GREEN).max(), 40)

    def test_far_marks_are_filled_one_by_one_and_close_ones_together(self):
        marks = numpy.zeros((1500, 2000), numpy.uint8)
        marks[100:130, 100:130] = marks[1400:1430, 1900:1930] = marks[150:170, 100:130] = 1
        self.assertEqual(len(erase.areas(marks, (4000, 3000))), 2)

    def test_marking_everything_or_nothing_is_refused(self):
        for value, code in ((255, 'err_photo_mark_all'), (0, 'err_photo_mark_none')):
            with self.subTest(value=value), self.assertRaises(CodedError) as caught:
                erase.erase(numpy.asarray(noisy()).copy(), numpy.full((500, 800), value, numpy.uint8), 'erase')
            self.assertEqual(caught.exception.code, code)

    def test_a_patch_from_another_picture_is_refused(self):
        with self.assertRaises(CodedError):
            erase.lay(numpy.zeros((50, 50, 3), numpy.uint8), numpy.zeros((40, 40, 4), numpy.uint8), 20, 0)


class InkTest(unittest.TestCase):
    def test_ink_keeps_its_colour_and_paper_disappears(self):
        for shadow, lines, color in ((0, False, (25, 45, 140)), (0.6, False, (20, 20, 24)), (0.3, True, (180, 20, 30))):
            with self.subTest(shadow=shadow, lines=lines):
                made, verdict = ink.lift(numpy.asarray(signature(shadow, lines, color)))
                self.assertEqual(verdict, 'clear')
                self.assertTrue(560 < made.shape[1] < 640 and 150 < made.shape[0] < 230, made.shape)
                solid = made[made[:, :, 3] == 255][:, :3].mean(axis=0)
                self.assertLess(numpy.abs(solid - color).max(), 22)
                self.assertLess((made[:, :, 3] > 0).mean(), 0.15)

    def test_an_empty_sheet_is_not_a_signature(self):
        with self.assertRaises(CodedError) as caught:
            ink.lift(numpy.asarray(signature(0.3, writing=False)))
        self.assertEqual(caught.exception.code, 'err_photo_no_ink')


class PhotoCase(StepsCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(work, 'WORKER', Path(fake_photo.__file__)))
        for name in ('background', 'erase'):
            self.addCleanup(SOUND_PACKS[name].remove)

    def ready(self, *names):
        for name in names:
            pack = SOUND_PACKS[name]
            pack.folder.mkdir(parents=True, exist_ok=True)
            pack.finish()

    def result(self, url, **data):
        job_id = self.call('post', url, **data)['job_id']
        state = self.wait(f'/api/anki/jobs/{job_id}')
        self.assertEqual(state['status'], 'completed', state)
        return job_id, state['result']

    def failed(self, job_id):
        state = self.wait(f'/api/anki/jobs/{job_id}')
        self.assertEqual(state['status'], 'failed', state)
        return state['error']

    def saved(self, **data):
        job_id = self.call('post', '/api/photo/save', **data)['job_id']
        state = self.finished(job_id)
        return state, self.client.get(f'/api/jobs/{job_id}/download').data


class PhotoApiTest(PhotoCase):
    def test_a_background_is_removed_and_corrected_by_hand(self):
        self.ready('background')
        file_id = self.upload('zdjęcie.png', data_of(noisy()))
        look, seen = self.result('/api/photo/look', file_id=file_id)
        self.assertEqual((seen['width'], seen['height'], seen['work_width'], seen['jpg']), (800, 500, 800, False))
        self.assertEqual(self.client.get(f'/api/photo/{look}/view').status_code, 200)
        found, about = self.result('/api/photo/background', file_id=file_id)
        self.assertEqual(about, {'verdict': 'clear'})
        mask = pixels_of(self.client.get(f'/api/photo/{found}/mask').data)
        self.assertEqual((mask[250, 400], mask[10, 10]), (255, 0))
        marks = numpy.full((500, 800), 128, numpy.uint8)
        marks[0:60, 0:60] = 255
        state, data = self.saved(file_id=file_id, kind='background', found=found, marks=png_of(marks), ui_language='pl')
        made = pixels_of(data)
        self.assertEqual((made.shape, made[250, 400, 3], made[20, 20, 3], made[450, 700, 3]), ((500, 800, 4), 255, 255, 0))
        self.assertIn('bez_tla.png', str(state))
        _state, data = self.saved(file_id=file_id, kind='background', found=found, color='#0000ff', format='jpg')
        self.assertLess(numpy.abs(pixels_of(data)[450, 700].astype(int) - (0, 0, 255)).max(), 6)

    def test_erased_things_are_gone_and_every_other_pixel_is_the_same(self):
        self.ready('erase')
        original = noisy()
        file_id = self.upload('ulica.png', data_of(original))
        marks = numpy.zeros((500, 800), numpy.uint8)
        marks[145:355, 295:505] = 255
        first, about = self.result('/api/photo/erase', file_id=file_id, marks=png_of(marks))
        self.assertFalse(about['soft'])
        self.assertNotIn('patches', about)
        marks = numpy.zeros((500, 800), numpy.uint8)
        marks[20:60, 20:60] = 255
        second, _about = self.result('/api/photo/erase', file_id=file_id, marks=png_of(marks), patches=[first])
        over = pixels_of(self.client.get(f'/api/photo/{second}/over').data)
        self.assertEqual((over[40, 40, 3], over[250, 400, 3]), (255, 0))
        _state, data = self.saved(file_id=file_id, kind='erase', patches=[first, second])
        made, before = pixels_of(data), numpy.asarray(original)
        changed = (made != before).any(axis=2)
        inside = numpy.zeros((500, 800), bool)
        inside[145:355, 295:505] = inside[20:60, 20:60] = True
        self.assertFalse((changed & ~inside).any())
        self.assertLess(numpy.abs(made[250, 400].astype(int) - GREEN).max(), 40)

    def test_a_signature_from_paper(self):
        file_id = self.upload('kartka.jpg', data_of(signature(0.4), 'JPEG', quality=92))
        job_id, about = self.result('/api/photo/signature', file_id=file_id)
        self.assertEqual(about['verdict'], 'clear')
        shown = self.client.get(f'/api/photo/{job_id}/ink').data
        state, data = self.saved(file_id=file_id, kind='signature', ui_language='pl')
        self.assertTrue(numpy.array_equal(pixels_of(shown), pixels_of(data)))
        self.assertIn('kartka_podpis.png', str(state))

    def test_missing_models_and_wrong_requests(self):
        file_id = self.upload('a.png', data_of(noisy()))
        marks = png_of(numpy.full((500, 800), 128, numpy.uint8))
        self.assertEqual(self.call('post', '/api/photo/background', 400, file_id=file_id)['code'], 'err_background_model_missing')
        self.assertEqual(self.call('post', '/api/photo/erase', 400, file_id=file_id, marks=marks)['code'], 'err_erase_model_missing')
        self.assertEqual(self.call('post', '/api/photo/erase', 400, file_id=file_id)['code'], 'err_photo_mark_none')
        self.assertEqual(self.call('post', '/api/photo/erase', 400, file_id=file_id, marks='x!')['code'], 'err_photo_mask')
        self.assertEqual(self.call('post', '/api/photo/save', 400, file_id=file_id, kind='face')['code'], 'err_steps_unknown')
        self.assertIn('err_', self.call('post', '/api/photo/save', 404, file_id=file_id, kind='background', found='nic')['code'])
        self.ready('erase')
        small = self.call('post', '/api/photo/erase', file_id=file_id, marks=png_of(numpy.full((20, 20), 255, numpy.uint8)))['job_id']
        self.assertEqual(self.failed(small)['code'], 'err_photo_mask')
        look = self.result('/api/photo/look', file_id=file_id)[0]
        self.assertEqual(other_browser(self.app).get(f'/api/photo/{look}/view').status_code, 404)
        self.assertEqual({name: SOUND_PACKS[name].status()['size'] for name in ('background', 'erase')}, {'background': 143916968, 'erase': 208044816})

    def test_too_little_memory_is_told_before_the_work(self):
        self.ready('background')
        file_id = self.upload('a.png', data_of(noisy()))
        with mock.patch.object(machine, 'memory', return_value=(8000, 1500)):
            job_id = self.call('post', '/api/photo/background', file_id=file_id)['job_id']
            error = self.failed(job_id)
        self.assertEqual((error['code'], error['details']), ('err_photo_memory', {'needed': 2.5, 'free': 1.5}))


class BackgroundStepTest(PhotoCase):
    def made(self, images, **options):
        self.ready('background')
        items = []
        for name, data in images:
            path = self.folder / name
            path.write_bytes(data)
            items.append(Item(str(path), name))
        context = self.context()
        return run_steps(checked_steps([{'id': 'background', 'options': options}]), items, context), context.notes

    def test_a_turned_photo_keeps_its_profile_and_forgets_the_place(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        exif = Image.Exif()
        exif[0x0112], exif[271], exif[0x8825] = 6, 'Aparat', {1: 'N', 2: (50.0, 3.0, 41.0)}
        made, notes = self.made([('kot.jpg', data_of(noisy(), 'JPEG', quality=95, exif=exif, icc_profile=profile))])
        with Image.open(made[0].path) as image:
            self.assertEqual((image.size, image.mode, image.info['icc_profile']), ((500, 800), 'RGBA', profile))
            self.assertEqual((image.getexif().get(271), dict(image.getexif().get_ifd(0x8825)), image.getexif().get(0x0112)), ('Aparat', {}, None))
            self.assertEqual(image.getpixel((250, 400))[3], 255)
        self.assertFalse([note for note in notes if note['count']])

    def test_one_photo_without_a_subject_does_not_stop_the_others(self):
        made, notes = self.made([('a.png', data_of(noisy())), ('las.png', data_of(noisy(ball=None)))], backdrop='white')
        self.assertEqual([item.name for item in made], ['a_bez_tla.png'])
        self.assertIn({'code': 'note_photo_nothing', 'count': 1, 'file': 'las.png'}, notes)
        with Image.open(made[0].path) as image:
            self.assertEqual((image.mode, image.getpixel((5, 5))), ('RGB', (255, 255, 255)))
        with self.assertRaises(CodedError) as caught:
            self.made([('las.png', data_of(noisy(ball=None)))])
        self.assertEqual(caught.exception.code, 'err_photo_nothing')

    def test_many_photos_come_back_in_one_archive(self):
        self.ready('background')
        files = [self.upload(name, data_of(noisy())) for name in ('a.png', 'b.png')]
        job_id = self.call('post', '/api/steps/run', steps=[{'id': 'background'}], file_ids=files)['job_id']
        self.finished(job_id)
        with zipfile.ZipFile(io.BytesIO(self.client.get(f'/api/jobs/{job_id}/download').data)) as archive:
            self.assertEqual(sorted(archive.namelist()), ['a_no_background.png', 'b_no_background.png'])

    def test_the_hidden_step_cannot_be_asked_for(self):
        file_id = self.upload('a.png', data_of(noisy()))
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=[{'id': 'write_photo'}], file_ids=[file_id])['code'], 'err_steps_unknown')
        self.assertEqual(expected_types(checked_steps([{'id': 'background'}]), ['heic']), ({'png'}, set()))


if __name__ == '__main__':
    unittest.main()
