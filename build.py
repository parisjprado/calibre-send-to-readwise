#!/usr/bin/env python3
"""Package the Send to Readwise Calibre plugin into SendToReadwise.zip."""

import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))

PLUGIN_FILES = [
    'LICENSE',
    '__init__.py',
    'api.py',
    'book_format.py',
    'check_worker.py',
    'config.py',
    'intro.py',
    'logger.py',
    'main.py',
    'plugin-import-name-send_to_readwise.txt',
    'state.py',
    'sync.py',
    'ui.py',
    'upload_manager.py',
    'upload_worker.py',
    'images/icon.png',
    'images/icon-for-dark-theme.png',
]


def build(output_path=None):
    out = output_path or os.path.join(ROOT, 'SendToReadwise.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
        for rel_path in PLUGIN_FILES:
            full_path = os.path.join(ROOT, rel_path)
            if not os.path.exists(full_path):
                raise FileNotFoundError('Missing plugin file: {}'.format(rel_path))
            zf.write(full_path, rel_path)
    print('Built {}'.format(out))
    return out


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else None
    build(target)
