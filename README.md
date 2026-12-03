# LightWave Scene Importer for Blender

Imports LightWave scenes (`.lws`) with their objects (`.lwo`) into Blender so
they render and animate the same way: hierarchy, pivots, animation, bones and
IK, subpatches, node materials, lights and cameras.

Verified against a LightWave render of a 1,047-item scene: the Blender
silhouette matches LightWave's alpha pass at 0.995 IoU.

## Install
1. `python tools/build_addon.py` (or download a release zip).
2. Blender 4.2+: Edit > Preferences > Add-ons > Install from Disk, pick the zip.
3. File > Import > LightWave Scene (.lws).

## Repository layout
```
lightwave_scene_importer/   the Blender add-on
  __init__.py               operator, UI options, registration
  lws.py                    scene reader + LightWave envelope evaluator
  lwo3.py                   LWO2/LWO3 object reader
  build_blender.py          builds the Blender scene (axes, pivots, hierarchy, motion)
  bones.py                  armatures, LightWave bone weights, IK
  materials.py              surface node graphs and classic surfaces -> shaders
  lights.py                 lights, falloff, environment
tests/                      pytest suite (parsers run without Blender)
  fixtures/make_legacy.py   builds a LightWave 6-style scene + LWO2 object
dev/                        verification tools (renders, alpha comparison, proxies)
tools/build_addon.py        builds dist/lightwave_scene_importer-<version>.zip
```

## Development
```
pip install pytest numpy pillow          # parser tests
pip install bpy                          # optional: Blender-as-a-module for import tests
python -m pytest
```
Match `bpy` to your Python version (bpy 5.x needs Python 3.13).

### Checking an import against LightWave
Render the LightWave scene's alpha pass, then:
```
python dev/render_alpha.py imported.blend blender_alpha.png 25
python dev/compare_alpha.py blender_alpha.png lightwave_alpha.png diff.png
```

## Conversion notes
- **Axes**: LightWave is Y-up left-handed, Blender Z-up right-handed. Points
  map (x, y, z) -> (x, z, y); heading/pitch/bank -> Euler YXZ (-P, -B, -H).
  The swap is a mirror, so polygon winding is reversed to keep normals outward.
- **Pivots** become object origins. LightWave positions children relative to
  the parent's mesh origin, so children get a parent-inverse of -pivot and keep
  LightWave's exact channel values.
- **Posed frame**: the scene's CurrentFrame, which is what LightWave's
  Render Current Frame (F9) renders.
- **IK**: the goaled bone's tip reaches the goal; the chain runs up to and
  includes the first IK anchor; all chain bones are solved.
- **Incidence node**: 1.0 facing the camera, 0.0 at a glancing angle.
- **Gradients**: key colours are blended over the background by key alpha.

## Approximated or not converted yet
- SkyTracer2 sky, LightWave image filters (HDR Expose etc.), volumetrics, fog
- Object dissolve below 100%, Octane materials, Crumple and other procedural
  textures (approximated), non-UV image projections (box-projected)
- Expressions, channel modifiers and motion plugins other than plain envelopes
- Falloff modes for lights only work in Cycles (EEVEE uses physical falloff)
- LightWave 5 scenes (LWSC 1–2)
