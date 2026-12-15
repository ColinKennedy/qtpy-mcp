"""Build a window of ``maya.cmds`` controls inside Maya. Run through ``MayaApp.run_script``.

Every control writes what it did into ``__main__.qtmcp_state`` (a dict), so a test can check the
effect of a click or a key press by value instead of by looking at the screen.
"""

import maya.cmds as cmds

import __main__

NAME = "qtmcpPanel"
state = {"clicks": 0, "double": 0, "text": "", "check": False, "menu": "", "radio": 1, "tab": ""}
__main__.qtmcp_state = state

if cmds.window(NAME, exists=True):
    cmds.deleteUI(NAME)
if cmds.objExists("qtmcpCube"):
    cmds.delete("qtmcpCube")
cmds.polyCube(name="qtmcpCube")


def _click(*_args):
    state["clicks"] += 1


def _text(value):
    state["text"] = value


def _check(value):
    state["check"] = bool(value)


def _menu(value):
    state["menu"] = value


def _radio(*_args):
    state["radio"] = cmds.radioButtonGrp("qtmcpRadio", query=True, select=True)


def _tab(*_args):
    state["tab"] = cmds.tabLayout("qtmcpTabs", query=True, selectTab=True)


cmds.window(NAME, title="qtmcp panel", widthHeight=(460, 520))
cmds.columnLayout("qtmcpColumn", adjustableColumn=True)
cmds.button("qtmcpButton", label="Count Click", command=_click, annotation="counts clicks")
cmds.textField("qtmcpText", text="", changeCommand=_text, enterCommand=_text)
cmds.checkBox("qtmcpCheck", label="Enable", value=False, changeCommand=_check)
cmds.floatSliderGrp(
    "qtmcpSlider",
    label="Move X",
    field=True,
    minValue=-10.0,
    maxValue=10.0,
    value=0.0,
    changeCommand=lambda v: cmds.setAttr("qtmcpCube.translateX", v),
    dragCommand=lambda v: cmds.setAttr("qtmcpCube.translateX", v),
)
cmds.intSliderGrp("qtmcpInt", label="Count", field=True, minValue=0, maxValue=20, value=3)
cmds.optionMenu("qtmcpMenu", label="Mode", changeCommand=_menu)
for item in ("alpha", "beta", "gamma"):
    cmds.menuItem(label=item)
cmds.radioButtonGrp(
    "qtmcpRadio", labelArray3=("one", "two", "three"), numberOfRadioButtons=3, select=1,
    onCommand1=_radio, onCommand2=_radio, onCommand3=_radio,
)  # fmt: skip
cmds.textScrollList("qtmcpList", numberOfRows=4, append=["cube", "sphere", "cone", "torus"])
cmds.scrollField("qtmcpNotes", text="notes", height=60)
cmds.tabLayout("qtmcpTabs", changeCommand=_tab)
cmds.columnLayout("qtmcpTabOne", adjustableColumn=True)
cmds.text(label="first tab")
cmds.setParent("..")
cmds.columnLayout("qtmcpTabTwo", adjustableColumn=True)
cmds.text(label="second tab")
cmds.setParent("..")
cmds.tabLayout("qtmcpTabs", edit=True, tabLabel=[("qtmcpTabOne", "One"), ("qtmcpTabTwo", "Two")])
cmds.showWindow(NAME)
