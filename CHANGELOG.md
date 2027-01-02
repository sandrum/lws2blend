# Changelog

## 0.6.5 — 2027-01-02
- The background image (Compositing panel) fills the frame behind the scene,
  as in LightWave. It lights nothing and is not reflected. Scene checks list
  it when it is missing.
- Fix: Image World pictures were read as panoramas and turned the wrong way,
  so scenes were lit from the wrong side and with the wrong colours.
  LightWave reads them as angular maps (light probes), with the picture's
  centre straight ahead.
- Fix: in scenes saved before LightWave 2019, a light with no falloff setting
  does not fade. It was imported as inverse distance squared with a range of
  1 m, which left it almost off.
- Fix: one physically based or reflecting surface made every classic surface
  in the scene shine with the sky and the objects around it. Classic
  highlights see lights only again, unless the scene has physically based
  metal, glass or clear coat; reflecting classic surfaces still show the sky.

## 0.6.4 — 2027-01-02
- Turbulence2D, Turbulent Noise, Turbulence and Honeycomb nodes, with their
  colour and alpha outputs, backgrounds and blending modes. Surfaces masked
  or coloured by them came out plain before.
- Fresnel, Color Layer, Scalar Layer, Bump Layer, Scalar, Color, Add, Vec Add,
  Vec Add 4 and Clamp nodes, and the Input node's ray distance and normals.
- Pictures projected from a reference object.
- NormalMap nodes with cubic projection.
- Glass (Dielectric, and transparent Principled surfaces) is coloured by its
  transmittance and depth.
- Fix: scenes saved before LightWave 2018 were too dark on Principled and
  other physical surfaces, and newer ones too bright on Standard and classic
  surfaces, by a factor of pi. LightWave strengthens the lights of older
  scenes, for every surface, and the importer now does the same.
- Fix: area and linear lights were four times too bright.
- Fix: classic texture layers were stacked upside down, and an alpha layer
  masked the layer above it instead of the one below. Subtract and Multiply
  blending now give LightWave's results.
- Fix: Turbulence and Fractal Noise layers have LightWave's octaves, contrast
  and range. The pattern is still Blender's own.
- Fix: in sRGB scenes, 8-bit pictures used as data (metallic, normal maps)
  are converted from sRGB, as LightWave does.
- Fix: transparent Standard and classic surfaces no longer glow at full
  strength.
- Fix: a wire into an Image node's Blending input is no longer ignored.
- Fix: an object with more than 8 UV maps stopped the import. The ones
  Blender has no room for are left out and listed in the log.

## 0.6.3 — 2027-01-02
- Multiply Material and Add Materials nodes. Surfaces using them lost their
  whole node material before. The Occlusion node that usually feeds them
  becomes Ambient Occlusion.
- NormalMap nodes, with their UV map, strength and flipped channels (DirectX
  maps), wired to a material or to the Surface node.
- Bump from Image nodes, wired to a material or to the Surface node, with the
  strength LightWave gives it, also together with a normal map.
- UDIM tile sets load as one tiled image; they were a flat colour before.
  `tools/check_scene.py` looks for them and for normal maps too.
- Image nodes layer over their background: wired or stored background and
  opacity, the picture's alpha channel, and the Normal, Additive, Subtractive,
  Multiply, Screen, Darken, Lighten and Difference blending modes. Only the
  top picture showed before.
- Vec Mul nodes (colour times occlusion maps, for example).
- Fix: pictures projected without UVs on Image and NormalMap nodes ignored
  the projection axis, rotation and centre, and the Reset and Mirror tiling.
- Fix: in classic texture layers (LightWave 5 to 2015 surfaces), pictures
  projected along Y were upside down, a heading rotation turned the wrong
  way, cubic sides were mirrored or turned, and spherical used the size.
- Fix: Image nodes with inverted colour were not inverted, and ones with
  inverted alpha were inverted in colour.
- Fix: a normal wired into a Principled BSDF node was ignored.
- Fix: LightWave's classic specular highlight follows bump and normals.
- The node features are matched to LightWave 2019 renders of test panels
  (`dev/make_node_test.py`), which the test suite compares with.

## 0.6.2 — 2026-12-28
- Automatic releases raise the patch version (0.6.1 to 0.6.2) instead of the
  minor one. Bigger steps are set with `tools/build_addon.py --set-version`.
- Fix: lights with falloff on in LightWave 2019 scenes (scene version 8) now
  fall off with inverse distance squared. LightWave 2019 has only Off and On,
  and On was read as the linear falloff of older versions.
- Fix: `NumLimitedBones` only limits bone weights in Limited Bones mode.
  LightWave 2019 writes it in every mode, so weights were cut to 4 bones in
  Full and Faster Bones scenes too.
- Fix: LightWave 5 surfaces with no diffuse value (mostly glowing ones) were
  given 100% diffuse and lit on top of their glow. The value is 0.
- Fix: textured glowing surfaces use the surface colour, not colour x diffuse.
- Fix: without radiosity, glowing surfaces and the ambient term no longer
  light other objects. A glowing backdrop sphere tinted the model blue.

## 0.6.1 — 2026-12-28
- The add-on's website link points to ivansanchez.com/lws2blend.

## 0.6.0 — 2026-12-22
- LightWave 5 and Amiga content: LWOB objects (surfaces, per-channel
  textures, patches, detail polygons), LightWave 5 scenes (motions in
  degrees and frames, 0-255 colours, renamed keywords, 1-based parent and
  target numbers, frame-size presets), Amiga volume paths such as
  `3D:Ship/Objects/Hull`, objects without a file extension, and IFF ILBM
  textures (indexed, Extra Half-Brite, HAM, 24-bit), decoded and packed into
  the .blend. Checked on Aminet's LEGO TIE Fighter (against its Amiga
  render) and Viper Mk2 scenes.
- Cylindrical and spherical image projections, with width and height
  repeats, instead of cubic.
- Without radiosity the backdrop no longer lights surfaces; in scenes made
  only of classic/Standard surfaces it is also hidden from highlights unless
  they reflect an image environment. Shiny dark parts came out mid grey and
  the LightWave 7-era car test was up to 2x too bright; now within about 20%.
- Scenes from before LightWave's colour management (LightWave 11 and
  older, with no ColorSpace settings) are treated as linear, as LightWave
  renders them: 8-bit images are not converted and the output is not
  gamma-corrected. They came out about twice as bright before (checked on
  three LightWave 7-era car models rendered in LightWave 2019).
- Luminous surfaces glow with their full surface colour; the glow was
  dimmed by the Diffuse value (a 20%-diffuse eye with 100% luminosity came
  out at a fifth of its brightness).
- In all-classic scenes the backdrop lights surfaces at 1/pi of its
  brightness (LightWave's radiosity treats the backdrop physically, while
  classic diffuse is pi-scaled for lights); the camera and reflections
  still see it at full brightness. A backdrop-lit demo scene went from 32%
  too bright to 12%.
- dev/make_demo_scene.py writes an original demo scene (a toy robot with
  props) for comparing LightWave and Blender renders.

## 0.5.0 — 2026-12-05
- Packaging for extensions.blender.org: minimum Blender is now 4.4 (the
  animation code uses the 4.4 Action API; 4.2/4.3 failed on animated
  scenes), the manifest has website, tags and a maintainer contact, the zip
  includes the GPL licence text, and the add-on no longer loads its own
  modules by file path (the tools and tests load them as a package).

## 0.4.0 — 2026-12-04
- Standard-material and classic surfaces shade like LightWave 2018+,
  measured with a calibration set (dev/make_std_test.py, four scenes, and
  dev/compare_std_test.py):
  - diffuse is pi times a physical diffuse for what the camera and
    reflections see, while light bounced by radiosity stays physical
    (direct light within 2%, bounce-only areas within about 8%);
  - the specular highlight is LightWave's tight, strong Phong-like lobe
    (width and peak fitted at 10% and 40% glossiness; within about 20% near
    the peak), in place of Principled's specular;
  - when every surface is classic/Standard, highlights see lights only,
    as in LightWave: objects are hidden from glossy rays, and the backdrop
    too when nothing uses Reflection.
  Tied to *Match LightWave Color Space*.
- Gradient texture layers driven by a weight map, slope or incidence angle
  (weight-map gradients are how artists paint where grime and rust may go;
  they were skipped, so the layers they mask applied everywhere).

## 0.3.0 — 2026-12-04
- Releases are versioned automatically: each push to main that changes the
  add-on publishes a release with the minor version raised (from v0.2.3 the
  next is v0.3.0). `tools/next_version.py` works the version out;
  `tools/build_addon.py --set-version X.Y.Z` stamps it (or a version chosen
  by hand) into the manifest, `bl_info` and `pyproject.toml`.
- Fix: items with some animated channels lost their static ones (e.g. an
  unanimated position next to an animated rotation stayed at 0,0,0),
  scattering posed hierarchies. Delta Plus + Unicorn scene: silhouette
  match 24% -> 99.8% against the LightWave render.
- Fix: camera pixel aspect (`PixelAspect`) was clamped away by Blender;
  it now sets Blender's horizontal pixel aspect.
- Texture layers inside Standard nodes (how LightWave 2018+ stores
  upgraded classic surfaces) are converted, with the classic texture stack
  shared with LWO2 surfaces: image maps with UV, planar and cubic
  projection (texture centre, size and rotation in object space),
  Turbulence / Fractal Noise procedurals, layer opacity, blending modes,
  alpha layers and negative. Gradient layers are still skipped.
- `tools/check_scene.py`: lists every object and image a scene (or every
  scene under a folder) needs, and which are missing or unreadable, using
  the importer's own file search. No Blender needed; exit status 1 when
  anything is missing.
- README: "Files a scene needs" section (what must accompany a `.lws`, how
  files are found, what happens when one is missing).
- Content directory and file search moved to `content.py` (no Blender
  needed), so its tests now run in CI.

## 0.2.3 — 2026-12-03
- Fix: the manifest tagline was longer than Blender's 64-character limit,
  so Blender refused to install the zip as an extension.
- CI: GitHub Action runs the tests and builds the zip on every push and
  pull request; on `main`, once both pass, it publishes the zip as release
  `v<version>` unless that version is already released.
- `tools/build_addon.py` checks the manifest against Blender's limits and
  that `bl_info`, `pyproject.toml` and the manifest agree on the version
  (`--check` to check without building).
- Fix: Bezier 2D keys (graph editor "Bezier" with time handles) are
  evaluated with their handles, as in the LightWave SDK, instead of as a
  plain ease. TCB/Hermite spans next to them use the handle's slope.
- Fix: envelopes with the Oscillate pre/post behaviour now play backwards
  on every other cycle instead of repeating.
- Missing or unreadable object files no longer stop the import: their items
  become placeholder empties (keeping children, targets and IK), the files
  are listed in the console and a warning is shown in Blender.
- Content directory detection picks the folder where the most object paths
  resolve, so a few missing files no longer make every object go missing.
- Object IK (optional, *Solve Object IK*): items with a Goal Object pull
  their IK-controlled heading/pitch/bank channels onto the goal, within
  HLimits/PLimits/BLimits, solved per frame at import. Off by default:
  LightWave's own solver often leaves these chains only partly solved, so
  the keyframed angles are usually the closer match.
- Content directory detection ignores absolute object paths, so scenes that
  mix content-relative and absolute paths (objects loaded from elsewhere)
  find their files again.
- Ambient light: `AmbientColor` × `AmbientIntensity` is added to every
  surface as a flat emission term (surface colour × ambient), the way
  LightWave lights unshadowed areas. Older scenes that relied on ambient no
  longer render nearly black.
- Tested on a 2004 LWSC 3 scene (Freedom Gundam, 85 layers of one LWO2
  object, 53 nulls, object IK): imports without errors.
- Checked against a second LightWave render (Serpent, 2024: 86 layers, 8
  lights, SkyTracer2 + Image World, radiosity): alpha IoU 0.993, brightness
  within 2% of LightWave.

## 0.2.2 — 2026-12-03
- Animated item settings: values written as `(envelope)` (camera zoom, focal
  distance, f-stop; light intensity, colour, cone angle; object dissolve)
  are read as curves and keyframed in Blender instead of breaking the import.
  Mixed values such as `LightColor (envelope) 0.5 0.25` keep their static
  channels.
- Pivot rotation is applied (LightWave T · Rpivot · R · S, degrees) via
  Blender's delta rotation, so rotation channels keep LightWave's values.
- Light intensity now lives in the light's power, so it can be animated.
- `dev/survey_library.py`: report which LightWave features a library uses.

## 0.2.1 — 2026-12-02
- Global illumination: LightWave radiosity, diffuse bounces and reflection /
  refraction limits map to Cycles light paths; render engine set to Cycles.
- Image World: the image follows the scene's 8-bit colour space (linear in
  LightWave scenes set that way), and its orientation now matches
  LightWave's (verified against a LightWave render: overall brightness
  within 1%, per-pixel error halved).

## 0.2.0 — 2026-12-02
- Bones: armatures with LightWave falloff weights (inverse distance^n,
  limited bones, strength, weight maps); IK goals/anchors as IK constraints.
- Materials: LWO3 node surfaces (Principled BSDF, Standard, Conductor,
  Dielectric, Image, Gradient, Incidence, Vertex Color) and LWO2 classic
  surfaces with image texture layers; smoothing angle; custom normals.
- Lights: distant/point/spot/area with LightWave falloff modes (Cycles);
  Image World environment; plugin enabled flags respected.
- LightWave colour-space settings (linear 8-bit images, linear output).
- Scenes from LightWave 6–9 (no item IDs); LWO2 objects; morph maps.
- Target items, shadow/camera visibility flags.
- Fixes: inside-out faces from the Y/Z mirror; empty Image nodes;
  scenes without SubPatchLevel.

## 0.1.0 — 2026-12-02
- LWO3 geometry, layers, UVs, subpatches; LWS hierarchy, pivots, envelopes
  (TCB/Hermite/Bezier/Linear/Stepped), camera; pose at current frame.
