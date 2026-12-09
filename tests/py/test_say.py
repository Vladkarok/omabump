"""omabump.i18n: the notifications' language (say, say_parts, part,
parts_cat), from Omarchy's language file and the plugin's catalogs, and
the English notes (english)."""

import os
import shutil
import time
import unittest

from omabump import i18n
from unit_helpers import ROOT, Scratch, tz

REAL = os.path.join(ROOT, "i18n")


class SayBase(Scratch):
    def say(self, language, key, *args, i18n_dir=REAL):
        """say with the language file holding language (None: no file)."""
        path = self.path("language")
        if language is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            self.put("language", language)
        return i18n.Catalog(i18n_dir, path).say(key, *args)


class Say(SayBase):
    def test_no_language_file_is_english(self):
        self.assertEqual(self.say(None, "notify.aheadBody"), "Not in Omarchy's repo yet. Build now is available.")

    def test_the_language_files_code_its_args_filled(self):
        self.assertEqual(self.say("ru", "notify.available", "Codex", "2.0"), "Доступно: Codex 2.0")
        self.assertEqual(self.say("ru", "notify.aheadBody"), "Ещё нет в repo Omarchy. Доступен Build now.")

    def test_the_code_trimmed_as_omarchy_reads_it(self):
        self.assertEqual(self.say(" uk\n\n", "notify.bodyOpen", "1.0"),
                         "Встановлено: 1.0. Відкрийте панель Omabump, щоб оновити.")

    def test_a_code_that_is_not_one_is_english(self):
        for code in ("../uk", "UK", "english", "uk ru", "u\x01k", "pt" + " " * 300):
            self.assertEqual(self.say(code, "notify.released", "Codex", "2.0"), "Codex 2.0 released", repr(code))

    def test_a_key_no_catalog_has_is_the_key(self):
        self.assertEqual(self.say("uk", "notify.nothing", "a"), "notify.nothing")

    def test_an_arguments_own_hole_stays_a_hole_with_no_argument_too(self):
        self.assertEqual(self.say(None, "notify.bodyNote", "%2"), "Installed: %2. %2.")

    def test_an_argument_that_looks_like_an_option_is_text(self):
        self.assertEqual(self.say(None, "notify.bodyNote", "-n", "--args"), "Installed: -n. --args.")
        self.assertEqual(i18n.part("note.misePinned", "-x", "-n")[0]["args"], ["-x", "-n"])


class Catalogs(SayBase):
    """A catalog directory of the test's own."""

    def setUp(self):
        super().setUp()
        self.cat = self.path("i18n")
        os.mkdir(self.cat)
        shutil.copy(os.path.join(REAL, "en.json"), os.path.join(self.cat, "en.json"))

    def catalog(self, code, text):
        self.put(f"i18n/{code}.json", text)

    def say_pt(self, key="notify.released", code="pt"):
        return self.say(code, key, "Codex", "2.0", i18n_dir=self.cat)

    def test_pt_br_then_its_base_language_pt_then_english(self):
        self.catalog("pt", '{"notify.released": "%1 %2 lançado"}')
        self.catalog("pt-BR", '{"notify.released": "%1 %2: nova versão", "notify.aheadBody": ""}')
        self.assertEqual(self.say_pt(code="pt-BR"), "Codex 2.0: nova versão")
        self.assertEqual(self.say_pt("notify.aheadBody", "pt-BR"), "Not in Omarchy's repo yet. Build now is available.")
        os.unlink(os.path.join(self.cat, "pt-BR.json"))
        self.assertEqual(self.say_pt(code="pt-BR"), "Codex 2.0 lançado")

    def test_a_catalog_it_cannot_take_is_english(self):
        for bad in ('{"notify.released": "%1 %2 lançado",', '["x"]', '"x"', '{"notify.released": 5}',
                    '{"notify.released": {"one": "x", "other": "y"}}',
                    '{"notify.released": "%1 %2 lançado"}\n{broken',
                    '{"notify.released": "%1 %2 lançado", "pad": "' + "x" * i18n.I18N_MAX_BYTES + '"}\n'):
            self.catalog("pt", bad)
            self.assertEqual(self.say_pt(), "Codex 2.0 released", bad[:60])

    def test_a_catalog_under_the_bound_though_large_is_read(self):
        self.catalog("pt", '{"notify.released": "%1 %2 lançado", "pad": "' + "x" * 200000 + '"}\n')
        self.assertEqual(self.say_pt(), "Codex 2.0 lançado")

    def test_a_catalog_that_is_a_link_is_english(self):
        self.put("pt-elsewhere.json", '{"notify.released": "%1 %2 lançado"}')
        os.symlink(self.path("pt-elsewhere.json"), os.path.join(self.cat, "pt.json"))
        self.assertEqual(self.say_pt(), "Codex 2.0 released")

    def test_what_a_string_grows_to_is_cut_at_1000_characters(self):
        self.catalog("pt", '{"notify.released": "' + "%1" * 40 + '"}')
        self.assertEqual(len(self.say("pt", "notify.released", "y" * 200, i18n_dir=self.cat)), 1000)

    def test_a_key_missing_in_the_language_is_english(self):
        self.catalog("pt", '{"notify.aheadBody": "Ainda não está no repo do Omarchy."}')
        self.assertEqual(self.say_pt(), "Codex 2.0 released")
        self.assertEqual(self.say_pt("notify.aheadBody"), "Ainda não está no repo do Omarchy.")

    def test_without_even_english_the_key(self):
        os.unlink(os.path.join(self.cat, "en.json"))
        self.catalog("pt", '{"notify.aheadBody": "x"}')
        self.assertEqual(self.say_pt(), "notify.released")


class Parts(Scratch):
    EXAMPLE = i18n.parts_cat(i18n.part("note.updateOff", "broken <tag> & 50%1"), i18n.part("note.missing", "sudo, curl"),
                             [{"key": "build.hold", "args": ["24", {"date": 1767225600}]}])

    def say_parts(self, code, parts):
        self.put("language", code)
        return i18n.Catalog(REAL, self.path("language")).say_parts(parts)

    def test_part_an_argument_goes_through_clean_text(self):
        self.assertEqual(self.EXAMPLE[0]["args"], ["broken ‹tag› ＆ 50%1"])

    def test_say_parts_in_english_and_ukrainian(self):
        with tz("EET-2"):
            when = time.strftime("%b %-d %H:%M", time.localtime(1767225600))
            self.assertEqual(self.say_parts("en", self.EXAMPLE),
                             "Update off: broken ‹tag› ＆ 50%1; Missing: sudo, curl; omarchy-pkgs holds new releases "
                             f"for 24 h, Build now from {when}")
            self.assertEqual(self.say_parts("uk", self.EXAMPLE),
                             "Оновлення вимкнено: broken ‹tag› ＆ 50%1; Бракує: sudo, curl; omarchy-pkgs притримує "
                             f"нові релізи на 24 год, Build now з {when}")
        self.assertEqual(when, "Jan 1 02:00")

    def test_parts_cat(self):
        self.assertEqual(i18n.parts_cat(), [])
        self.assertEqual(i18n.parts_cat([], []), [])
        self.assertEqual(i18n.parts_cat(self.EXAMPLE[:1], [], self.EXAMPLE[1:2]), self.EXAMPLE[:2])

    def test_say_parts_of_nothing(self):
        self.assertEqual(self.say_parts("en", []), "")

    def test_say_parts_of_what_a_hand_written_status_json_may_hold(self):
        odd = ["no part", {"key": "note.missing", "args": "sudo"}, {"key": "build.hold", "args": ["1", {"date": "x"}]}]
        self.assertEqual(self.say_parts("en", odd), "Missing: %1; omarchy-pkgs holds new releases for 1 h, Build now from ")


class English(unittest.TestCase):
    """i18n.english: status.json's English notes and the terminal's, by
    the plugin's own en.json, which must load whole: a key it lacks would
    be written as the key itself."""

    def test_the_shipped_catalog_loads_whole(self):
        with open(os.path.join(REAL, "en.json"), "rb") as f:
            size = len(f.read())
        self.assertLess(size, i18n.I18N_MAX_BYTES)
        self.assertEqual(i18n.I18N_DIR, os.path.realpath(REAL))
        self.assertEqual(i18n.english(i18n.part("note.misePinned", "1", "2")), "Pinned to 1, 2 exists")


if __name__ == "__main__":
    unittest.main()
