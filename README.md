# LightWave Scene Importer for Blender

[![Build](https://github.com/sandrum/lws2blend/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/sandrum/lws2blend/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/sandrum/lws2blend)](https://github.com/sandrum/lws2blend/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/sandrum/lws2blend/total)](https://github.com/sandrum/lws2blend/releases)
[![Blender 4.4+](https://img.shields.io/badge/Blender-4.4%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/download/)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

A Blender add-on that imports **LightWave 3D scenes (`.lws`)** together with
the **objects (`.lwo`)** they reference, and rebuilds them so they render and
animate in Blender the way they did in LightWave.

It is not a mesh-only importer. It reconstructs the whole scene: the item
hierarchy and pivots, animation curves, bones and IK, subpatches, surface
node graphs, lights, cameras and colour-space settings.

> **Status: alpha (v0.6).** Tested end to end on a production scene with
> 1,047 items, 999 object layers, a 30-bone IK rig, 106 node surfaces and
> 213 textures. The Blender render's silhouette matches LightWave's alpha
> pass at **0.995 IoU**, and overall brightness is within 1% of LightWave's
> render. Please open an issue with any scene that doesn't
> come through correctly.

## Features

| Area | What's converted |
|---|---|
| **Objects** | LWOB (LightWave 5 and the Amiga), LWO2 and LWO3; every layer as its own object with its pivot; repeated loads of the same layer share one mesh |
| **Geometry** | UV maps (including per-polygon UVs), LightWave custom normals, morph maps as shape keys, per-surface smoothing angle, double-sided surfaces |
| **Subpatches** | Subdivision Surface modifier at the scene's subpatch levels; in mixed layers only the subpatch faces are subdivided |
| **Hierarchy & motion** | Parenting, item pivots as object origins, animation baked with LightWave's own TCB / Hermite / Bezier / Linear / Stepped envelope math and pre/post behaviours; channel values stay identical to LightWave's |
| **Bones & IK** | One armature per boned object; LightWave bone weights (inverse-distance falloff, limited bones, strength, weight maps); IK goals and anchors as Blender IK constraints, so the IK stays live |
| **Materials** | LWO3 node surfaces (Principled BSDF, Standard, Conductor, Dielectric, Image, NormalMap, Gradient, Turbulence, Turbulence2D, Turbulent Noise, Honeycomb, Incidence, Fresnel, Occlusion, Color / Scalar / Bump Layer, Scalar, Color, Add, Clamp, Vec Add, Vec Mul, Vertex Color; pictures layered over each other with opacity, alpha and blending modes; combined with Multiply Material and Add Materials), bump and normal maps, UDIM tile sets, UV, planar, cylindrical, spherical and cubic projection, also from a reference object, glass coloured by its depth, and LWO2 classic surfaces; classic texture layers (on classic surfaces and inside Standard nodes) with UV, planar, cylindrical, spherical and cubic image projection (with repeats), Turbulence, Fractal Noise and Honeycomb, opacity, alpha layers and blending modes |
| **Textures** | Found by their stored path, then by file name anywhere in the content folder, so moved files and textures shared between projects still resolve |
| **Cameras** | Zoom factor and aperture, resolution, depth of field; target items become Track To constraints |
| **Lights** | Distant, point, spot, area and linear lights with colour, intensity, cone and soft edge, and shadows on or off; LightWave falloff modes (off, linear, inverse distance, inverse distance²) via Cycles light nodes |
| **Environment & GI** | Backdrop colour, Image World (an angular map, with orientation and colour space as in LightWave) and the background image, seen by the camera only; radiosity and bounce limits become Cycles light paths; disabled plugins are respected |
| **Scene** | Frame range and fps; posed at the scene's current frame, the frame LightWave's *Render Current Frame* (F9) renders; inactive items hidden from render; LightWave colour-space settings |
| **File versions** | Scenes from LightWave 5 onward, Amiga included: LightWave 5 scenes and objects, Amiga volume paths (`3D:Ship/Objects/Hull`), files with no extension (turn off the file browser's filter to pick such a scene) and Amiga IFF (ILBM) textures; LightWave 6+ scenes with or without item IDs |

## Installation

Requires **Blender 4.4 or later**.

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
| Lights & Environment | on | Convert lights, backdrop, Image World and background image |
| Match LightWave Color Space | on | Follow the scene's colour settings. With LightWave's *Linear* settings, 8-bit images load as non-colour data and the view transform is set to *Raw*. |
| Solve Object IK | off | Pull object IK chains (items with a Goal Object) onto their goals within their joint limits |
| Viewport Subdivision | 1 | Cap on viewport subdivision for subpatches |
| Use Scene Render Subdivision | on | Use each object's LightWave render subpatch level |

Tips:

- Render with **Cycles**. LightWave's light falloff modes rely on light node
  trees, which EEVEE ignores; EEVEE uses normal physical falloff.
- Heavy scenes are heavy in Blender too. If memory is tight, lower the render
  subdivision cap or set *Simplify* in Blender's render settings.

## Files a scene needs

A `.lws` file holds no geometry or images itself. It refers to its objects
(`.lwo`), and each object refers to the images its surfaces use. To convert
a scene fully, all of them must be on disk:

| File | Referenced by | Needed for |
|---|---|---|
| Scene (`.lws`) | – | hierarchy, animation, lights, cameras, settings |
| Objects (`.lwo`) | the scene | geometry, surfaces, bones' weights, morphs |
| Images (`.png`, `.jpg`, `.tga`, `.exr`, `.hdr`…) | objects' surfaces, and the scene's Image World and background image | textures, the environment and the backdrop |

LightWave stores these paths relative to the **content directory**, so keep
the folder structure the scene was saved with (typically `Scenes/`,
`Objects/` and `Images/` under one content folder). The importer looks for
each file:

1. at its stored path under the content directory (detected from the scene's
   location, or set with *Content Directory*);
2. at its absolute path, if LightWave stored one;
3. by file name anywhere under the content directory, so moved files and
   textures shared between projects still resolve.

If an object is still missing or can't be read, the import carries on: the
item becomes a placeholder empty (children, targets and IK keep working) and
Blender shows a warning listing the files. A missing image is reported in
the console (`missing image: …`) and its texture is left empty: node
surfaces keep an Image Texture node with no image, classic texture layers
are skipped.

### Checking a scene before importing

`tools/check_scene.py` lists every object and image a scene needs and
whether each one is found and readable, using the same search as the
importer. It runs without Blender (Python 3.11+ and numpy):

```bash
python tools/check_scene.py Scenes/robot.lws
python tools/check_scene.py "D:/LightWave content"        # every scene under the folder
python tools/check_scene.py robot.lws --content-dir "D:/LightWave content" -v
```

```
Scenes/robot.lws
  content directory: D:/LightWave content (detected)
  objects: 12 needed, 11 ok, 1 with problems
    MISSING    Objects/Robot/Arm_L.lwo
  images: 31 needed, 30 ok, 1 with problems
    MISSING    Images/Robot/metal_rough.png  (used by Objects/Robot/Body.lwo)
  note: images of the 1 object(s) with problems could not be checked

0 of 1 scene(s) complete
```

`-v` also lists the files that are fine, and where any moved file was found.
The exit status is 0 when every scene is complete and 1 otherwise, so it can
be used in scripts.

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
- **Bump:** LightWave's node bump depends on the UV tile, not on metres, and
  puts the picture through one more sRGB decode. Blender's Bump node works in
  metres, so its distance is set from the size of a UV tile on each surface.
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
- **Light strength:** LightWave 2018 and later shade physically, and make the
  lights of older scenes (scene version 6 and below) π times stronger to keep
  their look. The importer does the same, for every surface.
- **Ambient light:** LightWave's ambient colour × intensity lights every
  surface evenly, with no shadows. Each material gets an emission term of
  surface colour × ambient on top of its shading, which gives the same result.

## Limitations

Approximated or not converted yet:

- SkyTracer2 sky, image filters (HDR Expose etc.), volumetrics and fog
- Object dissolve below 100%
- Octane materials, Crumple, Crackle and other procedural textures
  (approximated). Turbulence and the other noises have LightWave's strength
  and detail, but the pattern itself is Blender's
- Gradient layers with inputs other than weight map, slope or incidence
  angle; shader layers inside surfaces; front projection (shown as cubic)
- An animated reference object (its textures stay as at the imported frame),
  and reference objects of classic texture layers; normal maps with
  cylindrical or spherical projection, and cubic ones can be off on sides
  that lean far away; the Image node's rarer blending modes, and Divide
  blending of texture layers
- Bump from nodes other than Image and Bump Layer (procedurals only); Multiply Material by a colour (its
  brightness is used); displacement wired to the Surface node
- Principled surfaces leaning far from the light can be up to about 10%
  brighter or darker than in LightWave, whose diffuse formula differs
- Standard/classic highlights are fitted between 10% and 40% glossiness;
  heavily layered specular textures can still come out brighter than in
  LightWave. In scenes made only of classic/Standard surfaces, other
  objects don't show in reflections
- Expressions, channel modifiers and motion plugins other than plain envelopes
- IK uses Blender's solver, so long chains can settle slightly differently
  than in LightWave
- Object IK can't reproduce LightWave's partly solved poses; it is off by
  default and, when on, reaches the goals fully
- LightWave 5: frame-size presets other than square pixels are best
  guesses; old plugins and procedural textures (Grid, Wood, Fractal Bumps)
  are skipped or approximated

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
  lwob.py                   LWOB (LightWave 5) object and surface reader
  lwsc1.py                  rewrites LightWave 5 scenes as version 3 for lws.py
  ilbm.py                   Amiga IFF ILBM image decoder
  content.py                finds the content directory, objects and images
  build_blender.py          builds the Blender scene (axes, pivots, hierarchy, motion)
  bones.py                  armatures, LightWave bone weights, IK
  ik.py                     object IK solver (Solve Object IK)
  layers.py                 classic texture layers (projections, procedurals, blending)
  materials.py              surface node graphs and classic surfaces → shaders
  lights.py                 lights, falloff, environment
tests/                      pytest suite
  fixtures/make_legacy.py   generates a LightWave 6-style scene and LWO2 object
dev/                        verification tools and the library survey
tools/build_addon.py        checks the manifest, builds dist/lightwave_scene_importer-<version>.zip
tools/next_version.py       the version the next release gets
tools/check_scene.py        lists the objects and images scenes need, and which are missing
```

### Versions and releases

Every push to `main` runs the tests and builds the add-on. When the add-on
code (`lightwave_scene_importer/`) changed since the newest release, CI
publishes a new release with the patch version raised (v0.6.0 → v0.6.1);
pushes that only touch docs, tests or CI rebuild without releasing. The
version is stamped into the zip's manifest, `bl_info` and `pyproject.toml`
at build time, so nothing needs editing by hand. To choose a version
yourself (a bigger step, such as 0.7.0 or 1.0.0), set it with

```bash
python tools/build_addon.py --set-version 1.0.0
```

and commit; CI uses any version higher than the newest release as is.
`python tools/next_version.py` shows what the next build will be.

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
