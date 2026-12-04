"""RU/EN/KK parity for the static UI strings, including the new route and demo keys."""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
NEW_KEYS = ("route.open2gis", "route.stop", "modelDemo.roads", "modelDemo.noteDistancesRoads")


def locale_blocks() -> dict[str, dict[str, str]]:
    source = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    blocks = {}
    for lang in ("ru", "en", "kk"):
        body = re.search(rf"\n  {lang}: \{{(.*?)\n  \}},", source, re.S).group(1)
        pairs = re.findall(r'\n    "([a-zA-Z0-9_.-]+)":\s*"((?:[^"\\]|\\.)*)"', body)
        keys = [key for key, _ in pairs]
        assert len(keys) == len(set(keys)), f"duplicate keys in {lang}"
        blocks[lang] = dict(pairs)
    return blocks


class I18nTests(unittest.TestCase):
    def test_all_locales_have_the_same_keys(self):
        blocks = locale_blocks()
        self.assertEqual(set(blocks["ru"]), set(blocks["en"]))
        self.assertEqual(set(blocks["ru"]), set(blocks["kk"]))

    def test_new_keys_are_translated_in_every_locale(self):
        blocks = locale_blocks()
        for key in NEW_KEYS:
            values = [blocks[lang][key] for lang in ("ru", "en", "kk")]
            self.assertTrue(all(v.strip() for v in values), key)
            self.assertEqual(len(set(values)), 3, f"{key} is not translated")
        self.assertIn("2ГИС", blocks["ru"]["route.open2gis"])
        self.assertIn("2GIS", blocks["en"]["route.open2gis"])
        self.assertIn("2ГИС", blocks["kk"]["route.open2gis"])

    def test_keys_used_by_the_ui_exist(self):
        defined = set(locale_blocks()["ru"])
        public = (STATIC / "js" / "public.js").read_text(encoding="utf-8")
        defined |= set(re.findall(r'"([a-zA-Z0-9_.-]+)"\s*:', public))
        used = set(re.findall(r'data-i18n(?:-ph)?="([^"]+)"', (STATIC / "index.html").read_text(encoding="utf-8")))
        for script in (STATIC / "js").glob("*.js"):
            used |= set(re.findall(r'\bt\("([a-zA-Z0-9_.-]+)"\)', script.read_text(encoding="utf-8")))
        self.assertEqual(sorted(used - defined), [])
        self.assertTrue(set(NEW_KEYS[:1]) <= used)


if __name__ == "__main__":
    unittest.main()
