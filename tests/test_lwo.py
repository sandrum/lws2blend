from conftest import load

lwo3 = load('lwo3')
materials = load('materials')


def test_lwo2_geometry(legacy_dir):
    o = lwo3.read_lwo(str(legacy_dir / 'Objects' / 'test.lwo'))
    assert o.version == 'LWO2'
    assert [l.name for l in o.layers] == ['Cube', 'Top']
    cube, top = o.layers
    assert cube.pivot == (0.0, 1.0, 0.0)
    assert len(cube.points) == 8 and len(cube.polys) == 6
    assert set(cube.poly_type) == {'FACE'} and set(top.poly_type) == {'PTCH'}
    assert top.parent == 0
    assert 'UVMap' in cube.uv_maps and len(cube.uv_maps['UVMap']) == 8
    assert list(cube.surf_tag) == [0] * 6 and o.tags == ['Body', 'Glow']


def test_lwo2_classic_surfaces(legacy_dir):
    s = materials.read_surfaces(str(legacy_dir / 'Objects' / 'test.lwo'))
    body, glow = s['Body'], s['Glow']
    assert body.legacy['COLR'] == (0.800000011920929, 0.6000000238418579, 0.4000000059604645)
    assert len(body.blocks) == 1
    blk = body.blocks[0]
    assert blk['channel'] == 'Color' and blk['image'] == 'Images/checker.png' and blk['uv'] == 'UVMap'
    assert glow.legacy['LUMI'] == 1.0
