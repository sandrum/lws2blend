# LightWave Scene Importer for Blender

[![Build](https://github.com/sandrum/lws2blend/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/sandrum/lws2blend/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/sandrum/lws2blend)](https://github.com/sandrum/lws2blend/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/sandrum/lws2blend/total)](https://github.com/sandrum/lws2blend/releases)
[![Blender 4.2+](https://img.shields.io/badge/Blender-4.2%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/download/)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

A Blender add-on that imports **LightWave 3D scenes (`.lws`)** together with
the **objects (`.lwo`)** they reference, and rebuilds them so they render and
animate in Blender the way they did in LightWave.

It is not a mesh-only importer. It reconstructs the whole scene: the item
hierarchy and pivots, animation curves, bones and IK, subpatches, surface
node graphs, lights, cameras and colour-space settings.

> **Status: alpha (v0.2).** Tested end to end on a production scene with
> 1,047 items, 999 object layers, a 30-bone IK rig, 106 node surfaces and
> 213 textures. The Blender render's silhouette matches LightWave's alpha
> pass at **0.995 IoU**, and overall brightness is within 1% of LightWave's
> render. Please open an issue with any scene that doesn't
> come through correctly.

## Features

| Area | What's converted |
|---|---|
| **Objects** | LWO2 and LWO3; every layer as its own object with its pivot; repeated loads of the same layer share one mesh |
| **Geometry** | UV maps (including per-polygon UVs), LightWave custom normals, morph maps as shape keys, per-surface smoothing angle, double-sided surfaces |
| **Subpatches** | Subdivision Surface modifier at the scene's subpatch levels; in mixed layers only the subpatch faces are subdivided |
| **Hierarchy & motion** | Parenting, item pivots as object origins, animation baked with LightWave's own TCB / Hermite / Bezier / Linear / Stepped envelope math and pre/post behaviours; channel values stay identical to LightWave's |
| **Bones & IK** | One armature per boned object; LightWave bone weights (inverse-distance falloff, limited bones, strength, weight maps); IK goals and anchors as Blender IK constraints, so the IK stays live |
| **Materials** | LWO3 node surfaces (Principled BSDF, Standard, Conductor, Dielectric, Image, Gradient, Incidence, Vertex Color) and LWO2 classic surfaces with image texture layers |
| **Textures** | Found by their stored path, then by file name anywhere in the content folder, so moved files and textures shared between projects still resolve |
| **Cameras** | Zoom factor and aperture, resolution, depth of field; target items become Track To constraints |
| **Lights** | Distant, point, spot, area and linear lights with colour, intensity, cone and soft edge, and shadows on or off; LightWave falloff modes (off, linear, inverse distance, inverse distance²) via Cycles light nodes |
| **Environment & GI** | Backdrop colour and Image World (orientation and colour space as in LightWave); radiosity and bounce limits become Cycles light paths; disabled plugins are respected |
| **Scene** | Frame range and fps; posed at the scene's current frame, the frame LightWave's *Render Current Frame* (F9) renders; inactive items hidden from render; LightWave colour-space settings |
| **File versions** | Scenes from LightWave 6 onward, both with item IDs (9.6+) and without them (6–9) |

## Installation

Requires **Blender 4.2 or later**.

1. Download `lightwave_scene_importer-<version>.zip` from
   [Releases](../../releases), or build it yourself with
   `python tools/build_addon.py`.
2. In Blender, go to **Edit › Preferences › Add-ons › Install from Disk…**
   and pick the zip.
3. Enable **LightWave Scene Importer (.lws)**.

## Usage

**File › Import › LightWave Scene (.lws)**

| Option | Default | |
|---|---|---|
| Content Directory | *(auto)* | LightWave content folder. If empty, it is found by walking up from the scene until the object paths resolve, so scenes saved in a `Scenes/` subfolder work. |
| Pose Frame | Current Frame | Frame to pose the scene at: the saved current frame, or the first frame of the render range |
| Import Animation | on | Bake LightWave motion envelopes to keyframes |
| Materials | on | Convert surfaces and textures |
| Lights & Environment | on | Convert lights, backdrop and Image World |
| Match LightWave Color Space | on | Follow the scene's colour settings. With LightWave's *Linear* settings, 8-bit images load as non-colour data and the view transform is set to *Raw*. |
| Solve Object IK | off | Pull object IK chains (items with a Goal Object) onto their goals within their joint limits |
| Viewport Subdivision | 1 | Cap on viewport subdivision for subpatches |
| Use Scene Render Subdivision | on | Use each object's LightWave render subpatch level |

Tips:

- Render with **Cycles**. LightWave's light falloff modes rely on light node
  trees, which EEVEE ignores; EEVEE uses normal physical falloff.
- Heavy scenes are heavy in Blender too. If memory is tight, lower the render
  subdivision cap or set *Simplify* in Blender's render settings.

## How the conversion works

- **Axes:** LightWave is Y-up and left-handed, Blender is Z-up and
  right-handed. Points map as (x, y, z) → (x, z, y), and heading/pitch/bank
  become an Euler `YXZ` rotation of (−P, −B, −H). The axis swap mirrors the
  geometry, so polygon winding is reversed to keep normals pointing outward.
- **Pivots:** each item's pivot becomes the Blender object's origin.
  LightWave positions a child relative to its parent's *mesh origin*, not
  the parent's pivot, so children get a parent-inverse offset of −pivot.
  Every location, rotation and scale value stays identical to LightWave's.
- **Bones:** LightWave bones point down +Z and Blender bones down +Y, and the
  same axis swap maps one onto the other. Rest and pose matrices therefore
  convert with the same rule as everything else.
- **IK:** the goaled bone's tip reaches the goal. The chain runs up through
  the parents to and including the first IK anchor, and every bone in the
  chain is solved. This was checked against a LightWave render.
- **Incidence node:** outputs 1.0 when facing the camera and 0.0 at a
  glancing angle, linear in angle.
- **Gradients:** each key's colour is blended over the gradient background
  by the key's alpha, as LightWave does.
- **Global illumination:** Cycles is a path tracer, so LightWave's radiosity
  maps to light-path bounce limits (radiosity off → no diffuse bounces). Image
  World images face LightWave's +Z at heading 0 and follow the scene's 8-bit
  colour-space setting.
- **Object IK:** with *Solve Object IK* on, every rotation channel set to
  the IK controller is solved together (damped least squares) so each goaled
  item reaches its Goal Object within its joint limits. LightWave's solver
  is incremental and frequently stops short, so the default keeps the
  keyframed angles instead.
- **Ambient light:** LightWave's ambient colour × intensity lights every
  surface evenly, with no shadows. Each material gets an emission term of
  surface colour × ambient on top of its shading, which gives the same result.

## Limitations

Approximated or not converted yet:

- SkyTracer2 sky, image filters (HDR Expose etc.), volumetrics and fog
- Object dissolve below 100%
- Octane materials, Crumple and other procedural textures (approximated)
- Non-UV image projections (box-projected)
- Expressions, channel modifiers and motion plugins other than plain envelopes
- IK uses Blender's solver, so long chains can settle slightly differently
  than in LightWave
- Object IK can't reproduce LightWave's partly solved poses; it is off by
  default and, when on, reaches the goals fully
- LightWave 5 scenes (LWSC 1–2)

## Development

```bash
pip install pytest numpy pillow     # parser and envelope tests (no Blender needed)
pip install bpy                     # optional: Blender as a module, for the import test
python -m pytest
```

`bpy` from PyPI must match your Python version (bpy 5.x needs Python 3.13).

```
lightwave_scene_importer/   the add-on
  __init__.py               import operator and options
  lws.py                    scene reader and LightWave envelope evaluator
  lwo3.py                   LWO2/LWO3 object reader
  build_blender.py          builds the Blender scene (axes, pivots, hierarchy, motion)
  bones.py                  armatures, LightWave bone weights, IK
  materials.py              surface node graphs and classic surfaces → shaders
  lights.py                 lights, falloff, environment
tests/                      pytest suite
  fixtures/make_legacy.py   generates a LightWave 6-style scene and LWO2 object
dev/                        verification tools and the library survey
tools/build_addon.py        builds dist/lightwave_scene_importer-<version>.zip
```

### Checking an import against LightWave

Render the scene's alpha pass in LightWave, import the scene into Blender and
save it, then compare:

```bash
python dev/render_alpha.py imported.blend blender_alpha.png 25
python dev/compare_alpha.py blender_alpha.png lightwave_alpha.png diff.png
```

`compare_alpha.py` prints the IoU and writes a diff image: white where both
renders cover the pixel, red where only LightWave does, blue where only
Blender does. For beauty renders on low-memory machines,
`dev/make_proxies.py` writes downscaled texture copies that
`dev/render_beauty.py --proxies` can swap in.

### Surveying a LightWave library

`dev/survey_library.py` reports which LightWave features a folder of scenes
and objects actually uses (plugins, animated settings, IK, polygon and vertex
map types, surface nodes, texture layers…), with file counts and examples.
It only reads files and needs nothing beyond the Python standard library:

```bash
python dev/survey_library.py "D:/path/to/LightWave content" -o survey.json
```

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).

LightWave is a trademark of its respective owner. This project is not
affiliated with or endorsed by LightWave or the Blender Foundation.
