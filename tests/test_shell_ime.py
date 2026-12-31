"""Drive the keyboard through its public event/state port."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.xang import lexicon
from tools.host.external.ime import INSERT, PASTE, REPLACE, Keyboard


class ShellIme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        terms = root / "terms.tsv"
        shell_terms = Path(__file__).resolve().parents[1] / "tools/host/shell/terms.tsv"
        # Model the competing IPADIC entries without requiring the full dictionary.
        terms.write_text(
            "に に 6754\nほん ホン 6142\nにほん 日本 15645\n"
            + shell_terms.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        cls.path = root / "words.rom"
        digest = lexicon.build(cls.path, terms=terms)
        cls.path.with_suffix(".sha256").write_text(digest + "\n", encoding="ascii")
        cls.keyboard = Keyboard(cls.path)

    def press(self, key, previous=None, text="", shift=False):
        return self.keyboard.input_port(
            {
                "key": key,
                "state": previous["state"] if previous else {},
                "text": text,
                "shift": shift,
            }
        )

    def test_nihon_is_one_segment(self):
        for raw in ("nihon", "nihonn"):
            with self.subTest(raw=raw):
                reading = self.press(INSERT, text=raw)
                kanji = self.press(32, reading)
                self.assertEqual(
                    (kanji["value"], kanji["parts"], kanji["span"]), ("日本", 1, [0, 2])
                )
                self.assertEqual(self.press(32, kanji)["value"], "にほん")
                self.assertEqual(self.press(27, kanji)["value"], reading["value"])
                self.assertEqual(self.press(13, kanji)["state"]["base"], "日本")

    def test_segments_and_candidates(self):
        reading = self.press(INSERT, text="nihongohenkan")
        self.assertEqual(reading["value"], "にほんごへんかn")
        first = self.press(32, reading)
        self.assertEqual(
            (first["value"], first["parts"], first["span"]), ("日本語変換", 2, [0, 3])
        )
        second = self.press(9, first)
        self.assertEqual((second["span"], second["total"]), ([3, 5], 3))
        alternate = self.press(32, second)
        self.assertEqual((alternate["value"], alternate["nth"]), ("日本語返還", 1))
        self.assertEqual(self.press(32, alternate, shift=True), second)
        self.assertEqual(self.press(37, alternate)["state"]["choices"], [0, 1])
        self.assertEqual(self.press(27, alternate), reading)
        commit = self.press(13, alternate)
        self.assertEqual(commit["state"]["base"], "日本語返還")
        self.assertEqual(commit["span"], [5, 5])
        self.assertEqual(self.press(13, commit)["action"], "send")

    def test_edit(self):
        msg = None
        for ch in "dentaku":
            msg = self.press(INSERT, msg, ch)
        self.assertEqual(self.press(13, self.press(32, msg))["value"], "電卓")
        self.assertEqual(self.press(118, msg)["value"], "デンタク")
        self.assertEqual(self.press(119, msg)["value"], "dentaku")
        self.assertEqual(self.press(8, msg)["state"]["raw"], "dentak")
        self.assertEqual(self.press(13, self.press(INSERT, text="n"))["value"], "ん")
        self.assertEqual(self.press(PASTE, msg, "na")["value"], "でんたくna")
        self.assertEqual(self.press(REPLACE, msg, "新")["value"], "新")
        self.assertEqual(self.press(INSERT, self.press(113), "ka")["value"], "ka")
        self.assertEqual(self.press(8)["action"], "delete")
        self.assertEqual(self.press(27)["action"], "home")

    def test_boundaries(self):
        full = self.press(INSERT, text="a" * 420)
        self.assertEqual(full["value"], "あ" * 420)
        self.assertEqual(self.press(INSERT, full, "a"), {"action": "full"})
        self.assertEqual(self.press(32, full)["parts"], 420)

    def test_invalid(self):
        for event in [
            None,
            {},
            {"key": True},
            {"key": 301},
            {"key": -6},
            {"shift": 1},
            {"state": []},
            {"text": "x" * 421},
            {"text": "\ud800"},
            {"text": 7},
            *(
                {"state": state}
                for state in [
                    {"phase": 6},
                    {"jp": False},
                    {"focus": -1},
                    {"choices": [0] * 421},
                    {"phase": 2, "raw": "a", "shown": "あ", "choices": [10000]},
                    {"phase": 2, "raw": "a", "shown": "あ", "choices": [0], "focus": 1},
                    {"base": "x" * 420, "raw": "a"},
                    {"shown": "a"},
                ]
            ),
        ]:
            if event and "key" not in event:
                event["key"] = 13
            with self.subTest(event=event), self.assertRaises(ValueError):
                self.keyboard.input_port(event)

    def test_dictionary(self):
        bad = self.path.with_name("bad.rom")
        bad.write_bytes(self.path.read_bytes())
        with self.assertRaises(ValueError):
            Keyboard(bad)
        bad.with_suffix(".sha256").write_text("0" * 64, encoding="ascii")
        with self.assertRaises(ValueError):
            Keyboard(bad)

    def test_private_requests(self):
        original = self.press(32, self.press(INSERT, text="dentaku"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            outputs = list(
                pool.map(lambda key: self.press(key, original)["value"], [32, 13] * 20)
            )
        self.assertEqual(outputs, ["でんたく", "電卓"] * 20)
        self.assertEqual(original["state"]["choices"], [0])
