import importlib
import os
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, 'lightwave_scene_importer')


def load(name):
    """Load one add-on module without running the package __init__ (which
    needs bpy): the modules go into a bare package, so their relative
    imports work."""
    if 'bpy' not in sys.modules:
        try:
            import bpy  # noqa: F401
        except ImportError:
            sys.modules['bpy'] = types.ModuleType('bpy')
    if 'lwsi' not in sys.modules:
        pkg = types.ModuleType('lwsi')
        pkg.__path__ = [PKG]
        sys.modules['lwsi'] = pkg
    return importlib.import_module('lwsi.' + name)


@pytest.fixture(scope='session')
def legacy_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp('legacy')
    subprocess.run([sys.executable, os.path.join(ROOT, 'tests', 'fixtures', 'make_legacy.py'), str(d)],
                   check=True, capture_output=True)
    return d
