import shutil
import tarfile
import tempfile
from pathlib import Path

from ..utils.exceptions import ConversionError
from . import model_files

RELEASES = 'https://github.com/k2-fsa/sherpa-onnx/releases/download'
PAPER = 'https://huggingface.co/PaddlePaddle/UVDoc_grid_v1_onnx/resolve/5bc4999aa3f5f2f47297bed660bba01e3782bda9'
CLEANER = 'https://huggingface.co/Ceva-IP/DPDFNet/resolve/dd6818d00f50c836fed43a6243ebe49116de5964/onnx'
BACKGROUND = 'https://huggingface.co/ZhengPeng7/BiRefNet-V2_lite-DIS5K/resolve/d7cd1a5619e74af544957590039dcc3268f68eab/onnx'
FILLER = 'https://huggingface.co/Carve/LaMa-ONNX/resolve/c3c0c9e468934d62e79c329e35d82dd09ff8c444'
PACKS = {
    'speakers': (
        {
            'address': f'{RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2', 'size': 6958444,
            'sha256': '24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488', 'folder': 'sherpa-onnx-pyannote-segmentation-3-0', 'keep': ('model.onnx', 'LICENSE'),
        },
        {
            'address': f'{RELEASES}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx', 'size': 26530589,
            'sha256': 'ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b', 'file': 'embedding.onnx',
        },
    ),
    'voice': (
        {
            'address': f'{RELEASES}/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2', 'size': 128774318,
            'sha256': '82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427', 'folder': 'sherpa-onnx-supertonic-3-tts-int8-2026-05-11',
            'keep': ('duration_predictor.int8.onnx', 'text_encoder.int8.onnx', 'vector_estimator.int8.onnx', 'vocoder.int8.onnx', 'tts.json', 'unicode_indexer.bin', 'voice.bin', 'LICENSE'),
        },
    ),
    'unbend': (
        {'address': f'{PAPER}/inference.onnx', 'size': 31664242, 'sha256': '2b1d1dbb0340f2f5bb855d840993a21baece3b141a5e0ba6d76b0f0ed506a96b', 'file': 'grid.onnx'},
    ),
    'clean': (
        {'address': f'{CLEANER}/dpdfnet2_48khz_hr.onnx', 'size': 10493337, 'sha256': '7f0575a5cec0ba4ffd8f8bd657e06d007e4ccdd955d76faab922b9d3291dc14b', 'file': 'model.onnx'},
    ),
    'background': (
        {'address': f'{BACKGROUND}/model.onnx', 'size': 143916968, 'sha256': '76ab71c2558d9cc77f53b63724edcd2bf7a42da8eeda48abc41b3332d42e8a52', 'file': 'model.onnx'},
    ),
    'erase': (
        {'address': f'{FILLER}/lama_fp32.onnx', 'size': 208044816, 'sha256': '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6', 'file': 'model.onnx'},
    ),
}
READY = 'ready'


class PackError(ConversionError):
    code = 'err_sound_model_download'


class SoundPack(model_files.ModelPack):
    failure = PackError

    def __init__(self, name):
        super().__init__(f'sound-{name}')
        self.name = name

    @property
    def parts(self):
        return PACKS[self.name]

    def ready(self):
        return self.folder is not None and (self.folder / READY).is_file()

    def file(self, name):
        if not self.ready():
            raise PackError('The model is not downloaded yet', code=f'err_{self.name}_model_missing')
        return str(self.folder / name)

    def download(self, on_progress, stopped):
        return self.ready() or super().download(on_progress, stopped)

    def finish(self):
        (self.folder / READY).touch()

    def fetch(self, part, on_bytes, stopped):
        if 'file' in part:
            return super().fetch(part, on_bytes, stopped)
        if all((self.folder / name).is_file() for name in part['keep']):
            return True
        packed = self.folder / 'pack.tar.bz2'
        if not model_files.fetch(part['address'], packed, part, on_bytes, stopped, PackError):
            return False
        try:
            with tempfile.TemporaryDirectory(dir=self.folder, ignore_cleanup_errors=True) as opened, tarfile.open(packed) as archive:
                wanted = [archive.getmember(f'{part["folder"]}/{name}') for name in part['keep']]
                archive.extractall(opened, wanted, filter='data')
                for name in part['keep']:
                    shutil.move(Path(opened, part['folder'], name), self.folder / name)
        except (OSError, KeyError, tarfile.TarError) as error:
            raise PackError('The model could not be unpacked') from error
        finally:
            packed.unlink(missing_ok=True)
        return True


speaker_models = SoundPack('speakers')
voice_models = SoundPack('voice')
unbend_model = SoundPack('unbend')
clean_model = SoundPack('clean')
background_model = SoundPack('background')
erase_model = SoundPack('erase')
SOUND_PACKS = {pack.name: pack for pack in (speaker_models, voice_models, unbend_model, clean_model, background_model, erase_model)}
