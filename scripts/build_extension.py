import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIREFOX = ROOT / 'extensions' / 'firefox'
CHROME = ROOT / 'extensions' / 'chrome'
BUILD = ROOT / 'extensions' / 'build'
SKIPPED = {'web-ext-artifacts', 'policies.example.json', 'icon.svg', 'manifest.json', '.amo-upload-uuid'}
ICON_SIZES = (16, 32, 48, 128)
MINIMUM_CHROME = '148'
PUBLIC_KEY = 'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAufBBEJfY5KrhpyIthKksVt5Z69HEfvB6K1Xw4P4qEV/ZYD69T4nCUs2V2Mj1sAa1OEWs1BRQYxVqVNVh42rk1nDvQk+IhZUVUWvNS64pODTG5q4l+7+Y0RqM65BX+KEteAIhnHnv4+pjhMKcWQmiZWKTWal/T/ix3thY85zsVYEjtx3CX6xg5zXODtngV5ZsVNk8CJ8lpa7gSJHnLve1DWLnKRGpVF/uVyMZnHdy9mmu8pOU9+KlsAqPjGKyRgbqwZwEqQfJsxFNB5PhSvV4xoDCnU6uUwOomERy6xsZ2m0tC5z3lrTGtXjjQH9nz8NDsO601LjNeK/C7DF5XMPdeQIDAQAB'
SHORTCUTS = {'_execute_action': 'Alt+Shift+O', 'open-panel': 'Alt+Shift+Q', 'snip-text': 'Alt+Shift+S', 'quick-card': 'Alt+Shift+F'}


def chrome_commands(commands):
    named = {'open-panel' if name == '_execute_sidebar_action' else name: command for name, command in commands.items()}
    return {
        name: {'description': command['description'], **({'suggested_key': {'default': SHORTCUTS[name]}} if name in SHORTCUTS else {})}
        for name, command in named.items()
    }


def chrome_manifest(source):
    icons = {str(size): f'icons/{size}.png' for size in ICON_SIZES}
    kept = {key: value for key, value in source.items() if key not in ('sidebar_action', 'browser_specific_settings')}
    return {
        **kept,
        'key': PUBLIC_KEY,
        'minimum_chrome_version': MINIMUM_CHROME,
        'permissions': [*source['permissions'], 'sidePanel', 'offscreen'],
        'action': {**source['action'], 'default_icon': icons},
        'background': {'service_worker': 'worker.js'},
        'side_panel': {'default_path': source['sidebar_action']['default_panel']},
        'commands': chrome_commands(source['commands']),
        'icons': icons,
    }


def build_chrome(target):
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(FIREFOX, target, ignore=lambda folder, names: SKIPPED & set(names) if Path(folder) == FIREFOX else ())
    shutil.copytree(CHROME, target, dirs_exist_ok=True)
    manifest = chrome_manifest(json.loads((FIREFOX / 'manifest.json').read_text(encoding='utf-8')))
    (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return target


def build_firefox(target):
    files = [path for path in sorted(FIREFOX.rglob('*')) if path.is_file() and path.relative_to(FIREFOX).parts[0] not in SKIPPED - {'icon.svg', 'manifest.json'}]
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(FIREFOX).as_posix())
    return target


def main():
    version = json.loads((FIREFOX / 'manifest.json').read_text(encoding='utf-8'))['version']
    print(build_chrome(Path(sys.argv[1]) if len(sys.argv) > 1 else BUILD / 'chrome'))
    if len(sys.argv) < 2:
        print(build_firefox(BUILD / f'omniconv-firefox-{version}.zip'))


if __name__ == '__main__':
    main()
