import importlib.util
import os
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, 'lightwave_scene_importer')


def load(name):
    """Load one add-on module without importing the package (which needs bpy)."""
    if 'bpy' not in sys.modules:
        try:
            import bpy  # noqa: F401
        except ImportError:
            sys.modules['bpy'] = types.ModuleType('bpy')
    spec = importlib.util.spec_from_file_location(f'lwsi_{name}', os.path.join(PKG, name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope='session')
def legacy_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp('legacy')
    subprocess.run([sys.executable, os.path.join(ROOT, 'tests', 'fixtures', 'make_legacy.py'), str(d)],
                   check=True, capture_output=True)
    return d
