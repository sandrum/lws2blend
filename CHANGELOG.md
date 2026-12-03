# Changelog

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
