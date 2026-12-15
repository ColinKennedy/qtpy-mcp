import maya.cmds as cmds

if cmds.window("qtmcpPanel", exists=True):
    cmds.deleteUI("qtmcpPanel")
if cmds.objExists("qtmcpCube"):
    cmds.delete("qtmcpCube")
