"""Helpers that keep Maya's main thread busy: a long refresh and running playback."""

import time

import maya.cmds as cmds

import __main__


def long_refresh(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        cmds.refresh(force=True)
    __main__.lc_refresh_done = True


def start_playback():
    cmds.file(new=True, force=True)
    cube = cmds.polyCube(name="lcPlayCube")[0]
    cmds.setKeyframe(cube, attribute="translateX", time=1, value=0)
    cmds.setKeyframe(cube, attribute="translateX", time=240, value=20)
    cmds.playbackOptions(minTime=1, maxTime=240, loop="continuous")
    cmds.playbackOptions(playbackSpeed=0, maxPlaybackSpeed=0)  # play every frame, as fast as it can
    cmds.play(forward=True)


def stop_playback():
    cmds.play(state=False)


__main__.lc_long_refresh = long_refresh
__main__.lc_start_playback = start_playback
__main__.lc_stop_playback = stop_playback
__main__.lc_refresh_done = False
