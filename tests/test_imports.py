import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ('app/services', 'app/routes', 'app/utils')
ALONE = """
import importlib, sys
for name in sys.argv[1:]:
    for known in [known for known in sys.modules if known == 'app' or known.startswith('app.')]:
        del sys.modules[known]
    try:
        importlib.import_module(name)
    except ImportError as error:
        print(name, error)
"""


class ImportsTest(unittest.TestCase):
    def test_every_module_loads_on_its_own(self):
        files = [path.relative_to(ROOT).with_suffix('') for folder in FOLDERS for path in sorted((ROOT / folder).rglob('*.py'))]
        names = ['.'.join(path.parts).removesuffix('.__init__') for path in files]
        done = subprocess.run([sys.executable, '-W', 'ignore', '-c', ALONE, *names], cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual((done.stdout, done.returncode), ('', 0), done.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
