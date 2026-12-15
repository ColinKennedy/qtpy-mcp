"""Popups inside Maya-hosted QML: ComboBox, Menu (with a submenu), ToolTip and Dialog.

The popups are Qt Quick Controls ``Popup`` items, not Maya menus, so they are reached through
``qt_active_popup`` and the QML-aware click, find and dialog tools.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator

import pytest

from tests.maya.conftest import MayaApp
from tests.maya.qml_support import HOSTINGS, QmlDemo, close_qml, open_qml
from tests.real.conftest import text_of


@pytest.fixture(scope="module", params=HOSTINGS)
def popups(request: pytest.FixtureRequest, maya: MayaApp) -> Iterator[QmlDemo]:
    page = open_qml(maya, "popups", request.param)
    yield page
    close_qml(maya, request.param)


@pytest.fixture
def page(popups: QmlDemo) -> QmlDemo:
    popups.text("qt_invoke_slot", ref=popups.ref("demoRoot"), method_name="closeAllPopups")
    popups.text("qt_set_property", ref=popups.ref("demoRoot"), property_name="status", value="idle")
    return popups


def eventually(check: Callable[[], bool], seconds: float = 6.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.2)
    return False


def status(page: QmlDemo) -> str:
    return page.label("statusLabel")


def click_text(page: QmlDemo, text: str) -> None:
    """Click the visible popup entry with exactly this text (popup items appear lazily)."""
    refs: list[str] = []

    def found() -> bool:
        out = page.text("qt_find_widget", text=text, visible_only=True)
        refs[:] = [
            m.group(1)
            for line in out.splitlines()
            if f'"{text}"' in line or f"'{text}'" in line
            for m in [re.search(r"\[ref=([^\]]+)\]", line)]
            if m
        ]
        return bool(refs)

    assert eventually(found), f"no visible popup entry {text!r}"
    page.text("qt_click", ref=refs[-1])


def test_combo_box_popup_lists_choices_and_picks_one(page: QmlDemo) -> None:
    page.text("qt_click", ref=page.ref("colorCombo"))

    popup = page.text("qt_active_popup")
    assert "Popup" in popup or "ComboBox" in popup, popup
    click_text(page, "Green")

    assert eventually(lambda: status(page) == "picked Green"), status(page)
    page.text("qt_expect", ref=page.ref("colorCombo"), kind="property",
              property_name="currentText", expected="Green", timeout_ms=3000)  # fmt: skip


def test_set_value_on_combo_box_without_opening_it(page: QmlDemo) -> None:
    page.text("qt_set_value", ref=page.ref("colorCombo"), value="Blue")

    page.text("qt_expect", ref=page.ref("colorCombo"), kind="property",
              property_name="currentText", expected="Blue", timeout_ms=3000)  # fmt: skip


def test_context_menu_choice_by_name(page: QmlDemo) -> None:
    page.text("qt_mouse", ref=page.ref("menuArea"), action="context_menu", choose="Copy")

    assert eventually(lambda: status(page) == "copied"), status(page)


def test_context_menu_stays_open_and_a_submenu_item_can_be_clicked(page: QmlDemo) -> None:
    page.text("qt_mouse", ref=page.ref("menuArea"), action="context_menu")
    assert "Menu" in page.text("qt_active_popup")

    click_text(page, "More")
    click_text(page, "Deep")

    assert eventually(lambda: status(page) == "deep"), status(page)


def test_tooltip_shows_on_hover(page: QmlDemo) -> None:
    page.text("qt_mouse", ref=page.ref("tipButton"), action="move")

    def shown() -> bool:
        found = page.call("qt_find_widget", text="a tip", visible_only=True)
        return not found.is_error and "Found" in text_of(found)

    assert eventually(shown)


def test_dialog_is_found_and_accepted(page: QmlDemo) -> None:
    page.text("qt_click", ref=page.ref("dialogButton"))
    popup = page.text("qt_active_popup")
    assert "confirmDialog" in popup, popup

    page.text("qt_dialog", action="accept")

    assert eventually(lambda: status(page) == "accepted"), status(page)


def test_modal_dialog_blocks_the_page_underneath(page: QmlDemo) -> None:
    page.text("qt_click", ref=page.ref("dialogButton"))
    assert "confirmDialog" in page.text("qt_active_popup")

    result = page.call("qt_click", ref=page.ref("colorCombo"))

    assert result.is_error
    assert "covered" in text_of(result) or "not actionable" in text_of(result)
    page.text("qt_dialog", action="reject")
    assert eventually(lambda: status(page) == "rejected"), status(page)
