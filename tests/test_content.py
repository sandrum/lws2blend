"""Finding a scene's content directory and files (no Blender needed)."""
from conftest import load

lws = load('lws')
content = load('content')


def scene_with(*paths):
    sc = lws.Scene()
    for k, path in enumerate(paths):
        it = lws.Item('object', f'1000000{k}')
        it.path = path
        sc.items.append(it)
    return sc


def test_content_dir_ignores_absolute_object_paths(tmp_path):
    """A scene mixing content-relative and absolute object paths still finds
    its content directory (LightWave writes absolute paths for objects
    loaded from outside it)."""
    (tmp_path / 'Objects').mkdir()
    (tmp_path / 'Objects' / 'a.lwo').write_bytes(b'')
    (tmp_path / 'Scenes').mkdir()
    sc = scene_with('Objects/a.lwo', 'D:Elsewhere/Objects/b.lwo')
    assert content.guess_content_dir(str(tmp_path / 'Scenes' / 'x.lws'), sc) == str(tmp_path)


def test_content_dir_found_despite_missing_objects(tmp_path):
    (tmp_path / 'Objects').mkdir()
    (tmp_path / 'Objects' / 'a.lwo').write_bytes(b'')
    (tmp_path / 'Scenes').mkdir()
    sc = scene_with('Objects/a.lwo', 'Objects/gone.lwo')
    assert content.guess_content_dir(str(tmp_path / 'Scenes' / 'x.lws'), sc) == str(tmp_path)
    # nothing resolves anywhere: fall back to the scene's folder
    sc.items[0].path = 'Objects/also_gone.lwo'
    assert content.guess_content_dir(str(tmp_path / 'Scenes' / 'x.lws'), sc) == str(tmp_path / 'Scenes')


def test_resolver_finds_moved_files_by_name(tmp_path):
    (tmp_path / 'Textures' / 'old').mkdir(parents=True)
    (tmp_path / 'Textures' / 'old' / 'Skin.PNG').write_bytes(b'x')
    r = content.ContentResolver(str(tmp_path))
    assert r.resolve('Images/skin.png') == str(tmp_path / 'Textures' / 'old' / 'Skin.PNG')
    assert r.resolve('C:/Users/someone/Images/nothere.png') is None


def test_image_world_paths_skip_disabled_plugins():
    sc = lws.Scene()
    body = ['0 0 0 1', '{ Still', '"Images/sky.hdr"', '}']
    sc.settings['Plugin'] = [('EnvironmentHandler', 'LW_ImageWorld', body),
                             ('EnvironmentHandler', 'SkyTracer2', [])]
    assert content.image_world_paths(sc) == ['Images/sky.hdr']
    sc.settings['PluginDisabled'] = [('EnvironmentHandler', 'LW_ImageWorld')]
    assert content.image_world_paths(sc) == []
