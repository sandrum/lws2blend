"""Import LightWave scenes (.lws) with their objects (.lwo) into Blender."""

bl_info = {
    "name": "LightWave Scene Importer (.lws)",
    "author": "Ivan Sanchez",
    "version": (0, 2, 3),
    "blender": (4, 4, 0),
    "location": "File > Import > LightWave Scene (.lws)",
    "description": "Imports LightWave scenes: layered LWO2/LWO3 objects, "
                   "hierarchy, pivots, animation, bones and IK, subpatches, "
                   "node materials, lights and cameras",
    "category": "Import-Export",
}

import bpy
from bpy.props import StringProperty, BoolProperty, IntProperty, EnumProperty
from bpy_extras.io_utils import ImportHelper


class IMPORT_SCENE_OT_lws(bpy.types.Operator, ImportHelper):
    """Import a LightWave scene and the objects it references"""
    bl_idname = "import_scene.lightwave_lws"
    bl_label = "Import LightWave Scene"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".lws"
    # .scn and no extension: LightWave 5 and Amiga scenes (turn the file
    # browser's filter off to see files without an extension)
    filter_glob: StringProperty(default="*.lws;*.scn", options={'HIDDEN'})

    content_dir: StringProperty(
        name="Content Directory",
        description="LightWave content directory. Leave empty to detect it "
                    "from the scene location",
        subtype='DIR_PATH', default="")
    frame_mode: EnumProperty(
        name="Pose Frame",
        items=[('CURRENT', "Current Frame", "Frame the scene was saved on "
                "(what LightWave's Render Current Frame uses)"),
               ('FIRST', "First Render Frame", "First frame of the render range")],
        default='CURRENT')
    bake_animation: BoolProperty(
        name="Import Animation",
        description="Bake LightWave motion envelopes to Blender keyframes",
        default=True)
    subdiv_view: IntProperty(
        name="Viewport Subdivision", min=0, max=6, default=1,
        description="Cap on viewport subdivision for LightWave subpatches")
    use_scene_render_subdiv: BoolProperty(
        name="Use Scene Render Subdivision", default=True,
        description="Use each object's LightWave render subpatch level")
    build_materials: BoolProperty(
        name="Materials", default=True,
        description="Convert LightWave surfaces (node graphs and classic) to "
                    "Blender materials with textures")
    import_lights: BoolProperty(
        name="Lights & Environment", default=True,
        description="Convert lights (with LightWave falloff) and the backdrop/Image World")
    match_color: BoolProperty(
        name="Match LightWave Color Space", default=True,
        description="Use the scene's colour-space settings: linear 8-bit images "
                    "are read as non-colour data, and linear output uses the Raw "
                    "view transform. Standard and classic surfaces get LightWave's "
                    "diffuse brightness (pi times a physical diffuse)")
    solve_object_ik: BoolProperty(
        name="Solve Object IK", default=False,
        description="Pull object IK chains (items with a Goal Object) onto their "
                    "goals, within their joint limits. LightWave often renders "
                    "these chains only partly solved, so this is off by default")
    subdiv_render: IntProperty(
        name="Render Subdivision Cap", min=0, max=6, default=3,
        description="Cap on render subdivision when not using scene levels")

    def execute(self, context):
        from . import build_blender
        from .lws import read_lws
        frame = None
        if self.frame_mode == 'FIRST':
            sc = read_lws(self.filepath)
            frame = int(sc.settings.get('FirstFrame', [[1]])[0][0])
        sc, _ = build_blender.import_lws(
            self.filepath,
            content_dir=bpy.path.abspath(self.content_dir) or None,
            frame=frame,
            subdiv_view=self.subdiv_view,
            subdiv_render=None if self.use_scene_render_subdiv else self.subdiv_render,
            bake_animation=self.bake_animation,
            build_materials=self.build_materials,
            import_lights=self.import_lights,
            match_color=self.match_color,
            solve_object_ik=self.solve_object_ik)
        if sc.missing_objects:
            names = ', '.join(sorted(sc.missing_objects))
            self.report({'WARNING'},
                        f"{len(sc.missing_objects)} object file(s) not loaded, "
                        f"placeholders created: {names}. Check the Content Directory.")
        return {'FINISHED'}


def menu_func_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_lws.bl_idname,
                         text="LightWave Scene (.lws)")


def register():
    bpy.utils.register_class(IMPORT_SCENE_OT_lws)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_lws)
