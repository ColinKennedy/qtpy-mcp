"""Fill the scene with ``COUNT`` polyCubes in a grid; runs inside Maya."""

import maya.cmds as cmds

cmds.file(new=True, force=True)
cmds.undoInfo(state=False)
try:
    side = int(COUNT**0.5) + 1  # noqa: F821
    for index in range(COUNT):  # noqa: F821
        cube = cmds.polyCube(name=f"lcGrid{index}", constructionHistory=False)[0]
        cmds.xform(cube, translation=((index % side) * 2.0, 0, (index // side) * 2.0))
finally:
    cmds.undoInfo(state=True)
cmds.select(clear=True)
