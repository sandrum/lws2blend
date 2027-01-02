"""tools/check_scene.py: every object and image a scene needs (no Blender)."""
import importlib.util
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('check_scene', os.path.join(ROOT, 'tools', 'check_scene.py'))
check_scene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_scene)


@pytest.fixture
def content(legacy_dir, tmp_path):
    """A private copy of the generated legacy content folder."""
    d = tmp_path / 'content'
    shutil.copytree(legacy_dir, d)
    return d


def problems(rep):
    return {(f['kind'], f['path']): f['problem'] for f in rep['files'] if f['problem']}


def test_complete_scene(content, capsys):
    rep = check_scene.Checker().check(str(content / 'Scenes' / 'old.lws'))
    assert rep['content_dir'] == str(content)
    assert [(f['kind'], f['path'], f['problem']) for f in rep['files']] == [
        ('object', 'Objects/test.lwo', None),
        ('image', 'Images/checker.png', None)]
    assert check_scene.main([str(content / 'Scenes' / 'old.lws')]) == 0
    assert '1 of 1 scene(s) complete' in capsys.readouterr().out


def test_missing_unreadable_and_moved_files(content, capsys):
    src = (content / 'Scenes' / 'old.lws').read_text()
    first = src.index('Objects/test.lwo')
    # first layer from a corrupt file, second still from test.lwo; plus a missing object
    src = src[:first] + 'Objects/bad.lwo' + src[first + len('Objects/test.lwo'):]
    src += '\nLoadObjectLayer 1 Objects/gone.lwo\n'
    (content / 'Scenes' / 'broken.lws').write_text(src)
    (content / 'Objects' / 'bad.lwo').write_bytes(b'not a lightwave object')
    rep = check_scene.Checker().check(str(content / 'Scenes' / 'broken.lws'))
    p = problems(rep)
    assert p[('object', 'Objects/gone.lwo')] == 'missing'
    assert p[('object', 'Objects/bad.lwo')].startswith('unreadable:')
    assert ('object', 'Objects/test.lwo') not in p

    # an image moved to another folder is still found by name, as on import
    (content / 'Textures').mkdir()
    shutil.move(content / 'Images' / 'checker.png', content / 'Textures' / 'checker.png')
    rep = check_scene.Checker().check(str(content / 'Scenes' / 'old.lws'))
    img = next(f for f in rep['files'] if f['kind'] == 'image')
    assert img['problem'] is None and img['found'] == str(content / 'Textures' / 'checker.png')

    # deleted: missing, and the folder run reports both scenes as incomplete
    (content / 'Textures' / 'checker.png').unlink()
    assert check_scene.main([str(content)]) == 1
    out = capsys.readouterr().out
    assert 'MISSING    Images/checker.png  (used by Objects/test.lwo)' in out
    assert '0 of 2 scene(s) complete' in out


def test_image_world_image_and_content_dir_hint(content, capsys):
    src = (content / 'Scenes' / 'old.lws').read_text()
    src += ('\nPlugin EnvironmentHandler 1 LW_ImageWorld\n0 0 0 1\n{ Still\n'
            '  "Images/sky.hdr"\n}\nEndPlugin\n')
    (content / 'Scenes' / 'sky.lws').write_text(src)
    rep = check_scene.Checker().check(str(content / 'Scenes' / 'sky.lws'))
    assert problems(rep) == {('image', 'Images/sky.hdr'): 'missing'}

    # the background picture is checked too
    src += '\nBGImage\n{ Clip\n  { Still\n    "Images/clouds.jpg"\n  }\n}\n'
    (content / 'Scenes' / 'sky.lws').write_text(src)
    rep = check_scene.Checker().check(str(content / 'Scenes' / 'sky.lws'))
    assert problems(rep) == {('image', 'Images/sky.hdr'): 'missing',
                             ('image', 'Images/clouds.jpg'): 'missing'}

    # a scene moved away from its content: the hint points at --content-dir
    elsewhere = content.parent / 'elsewhere'
    elsewhere.mkdir()
    shutil.copy(content / 'Scenes' / 'old.lws', elsewhere / 'old.lws')
    assert check_scene.main([str(elsewhere / 'old.lws')]) == 1
    assert 'pass --content-dir' in capsys.readouterr().out
    assert check_scene.main([str(elsewhere / 'old.lws'), '--content-dir', str(content)]) == 0


def test_unreadable_scene(tmp_path):
    (tmp_path / 'bad.lws').write_text('not a scene\n')
    rep = check_scene.Checker().check(str(tmp_path / 'bad.lws'))
    assert rep['error']
