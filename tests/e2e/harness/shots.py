"""`lab shots`: screenshots of the panel in each row state of
tests/e2e/shots/scenarios.json, cropped to the panel and its card, a
contact sheet of them, a preview.png and a settings.png, in
.tests/e2e/shots/<lang> (an English run also copies the last two up a
directory)."""

import os
import re
import shutil
import subprocess
import time

from . import desk, vm
from .vm import LabError, note

OUT = os.path.join(vm.OUT_DIR, "shots")
STEPS = ("1-open", "2-keyboard", "3-row", "4-button")


def parse(args):
    lang, names = "en", []
    while args:
        arg, args = args[0], args[1:]
        if arg == "--lang":
            lang, args = (args[0], args[1:]) if args else ("", [])
        elif arg.startswith("--lang="):
            lang = arg.removeprefix("--lang=")
        else:
            names.append(arg)
    if not re.fullmatch(r"[a-z]{2,3}", lang) or not os.path.isfile(os.path.join(vm.ROOT, "i18n", f"{lang}.json")):
        raise LabError(f"no catalog i18n/{lang}.json for --lang '{lang}'")
    return lang, names


def take(name, sc):
    """The four shots of the shot scenario sc: as the panel opens, with the
    keyboard cursor on the target row, the pointer on the row, and on the
    row's main button."""
    desk.scene(sc)
    vm.desk("open")
    desk.shot(f"{name}-1-open")
    vm.desk("keys", *desk.select_keys(sc))
    desk.shot(f"{name}-2-keyboard")
    desk.point(sc["row"])
    desk.shot(f"{name}-3-row")
    desk.point(sc["button"])
    desk.shot(f"{name}-4-button")


def label_font():
    """A font ImageMagick knows for the sheet's labels; its default may need
    Ghostscript."""
    listing = vm.run(["magick", "-list", "font"], 60, stderr=subprocess.DEVNULL)[1]
    fonts = [f[1] for f in (line.split() for line in listing.splitlines()) if len(f) > 1 and f[0] == "Font:"]
    return next((f for f in fonts if re.search(r"Mono.*Regular$|Sans$", f)), None)


def cmd(args):
    t0 = time.monotonic()
    lang, names = parse(args)
    for name in names:
        desk.scenario(name)
    names = names or desk.names()
    out = os.path.join(OUT, lang)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(os.path.join(out, "full"))
    files = [f"{name}-{step}" for name in names for step in STEPS]
    try:
        desk.up(lang)
        for name in names:
            note(f"shots: {name}")
            take(name, desk.scenario(name))
        # The preview: the shipped list, Codex ahead of the repo with Build now
        # on, its row hovered between the name and the button, so the card
        # shows beside the panel and the pointer covers no text.
        note("shots: preview")
        desk.scene(desk.scenario("ahead-build-on") | {"keepOrder": True})
        vm.desk("open")
        desk.point((1686, 199))
        desk.shot("preview")
        # The settings, at their defaults, opened with s (docs/settings.png).
        note("shots: settings")
        desk.scene(desk.scenario("current"))
        vm.desk("open")
        vm.desk("keys", "s")
        desk.shot("settings")
        desk.fetch(os.path.join(out, "full"))
    finally:
        desk.down()
    for f in [*files, "preview", "settings"]:
        vm.must(["magick", os.path.join(out, "full", f"{f}.png"), "-crop", desk.FRAME, "+repage",
                 os.path.join(out, f"{f}.png")], 60, f"cropping {f}.png")
    if lang == "en":
        for f in ("preview.png", "settings.png"):
            shutil.copy(os.path.join(out, f), os.path.join(OUT, f))
    font = label_font()
    vm.must(["magick", "montage", *(["-font", font] if font else []), "-pointsize", "13", "-fill", "#c0caf5",
             "-background", "#16161e", "-label", "%t", *(f"{f}.png" for f in files), "-tile", "4x",
             "-geometry", "368x326+6+6", "sheet.png"], 300, "the contact sheet", cwd=out)
    note(f"shots: {len(files)} shots and sheet.png in {out} ({int(time.monotonic() - t0)} s)")
    missed = missed_buttons(names, os.path.join(out, "full"))
    if missed:
        raise LabError(f"shots: the button shot shows the row's card, not the button's, or its shots could not be "
                       f"compared: {', '.join(missed)} (is the scenario's button point off the button?)")
    return 0


def missed_buttons(names, full):
    """The scenarios among names with a main button whose 4-button shot, in
    the directory full, shows the row's card (its button point is off the
    button) or cannot be compared with its 3-row shot (desk.pixels_differ's
    0)."""
    def card_change(name):
        return desk.pixels_differ(os.path.join(full, f"{name}-3-row.png"), os.path.join(full, f"{name}-4-button.png"),
                                  desk.CARD_REGION)
    return [name for name in names
            if desk.has_main_button(desk.scenario(name)) and card_change(name) <= desk.OWN_CARD_PIXELS]
