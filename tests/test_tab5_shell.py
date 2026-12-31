"""Tab5 USB bridge tests, without a board or live inference."""

import unittest
import zlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image

from tools.host.tab5_shell import Shell, input_event, pack


class Tab5Shell(unittest.TestCase):
    def test_pixels(self):
        image = Image.new("RGB", (400, 740))
        for x, color in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            image.putpixel((x, 0), color)
        raw = BytesIO()
        image.save(raw, "PNG")
        data = zlib.decompress(pack(raw.getvalue()))
        self.assertEqual(len(data), 400 * 740 * 2)
        self.assertEqual(data[:6], bytes.fromhex("00 f8 e0 07 1f 00"))
        raw = BytesIO()
        image.crop((0, 0, 1, 1)).save(raw, "PNG")
        with self.assertRaises(ValueError):
            pack(raw.getvalue())

    def test_ports(self):
        self.assertEqual(input_event(b"tap", 399, 739, 9, 9), ["tap", 399, 739])
        self.assertIsNone(input_event(b"tap", 20, 30, 8, 9))
        self.assertIsNone(input_event(b"tap", 400, 30, 9, 9))
        self.assertEqual(input_event(b"key", -1, 65, 1, 0), ["key", -1, "A", True])
        self.assertEqual(input_event(b"draft", 2, 0, 0, 9), ["key", -5, "/undo", False])
        self.assertIn("DOS", input_event(b"draft", 1, 0, 0, 9)[2])
        self.assertIsNone(input_event(b"draft", 3, 0, 0, 9))
        self.assertIsNone(input_event(b"key", 115, 0, 0, 9))

    @patch("tools.host.tab5_shell.http.client.HTTPConnection")
    def test_suggest_and_resume(self, connection):
        with TemporaryDirectory() as root:
            saved = Path(root) / "revision"
            shell = Shell(19070, saved)
            frame = Mock(status=200)
            frame.read.return_value = b"data"
            frame.getheader.side_effect = {
                "X-Terminal": "session",
                "X-Revision": "revision",
                "X-Pending": "0",
                "X-Suggest": "wait",
                "X-Input-Rect": "16,445,368,64",
            }.get
            pending = Mock(status=204)
            pending.getheader.return_value = "poll"
            con = connection.return_value
            con.getresponse.side_effect = [frame, pending, Mock(status=404), frame]
            self.assertEqual(shell.frame(["draw"]), (445, b"data"))
            self.assertIsNotNone(shell.suggest)
            self.assertEqual(saved.read_text(), "revision")
            self.assertIsNone(shell.frame(["suggest"]))
            self.assertIsNotNone(shell.suggest)
            # A lost session can safely redraw but must never replay Enter.
            shell.frame(["key", 13, "", False])
            self.assertIn('["draw"]', con.request.call_args.args[2])
            self.assertIn('"provider": "muse"', con.request.call_args.args[2])
            self.assertEqual(Shell(19070, saved).revision, "revision")
