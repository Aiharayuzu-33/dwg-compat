"""Opt-in integration tests using a copy of AutoCAD's stock acadiso.dwt."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dwg_compat as dc

TEMPLATE = os.environ.get("DWG_COMPAT_TEST_DWT")
DIM = """(command-s "_.DIMLINEAR" "_non" '(0 0) "_non" '(50 0) "_non" '(30 20))"""
SPACES = [
    DIM,
    """(command-s "_.MLEADER" "_non" '(30 50) "_non" '(70 80) "demo")""",
    '(command-s "_.-LAYER" "_make" "guard" "")',
    DIM,
    '(command-s "_.-LAYER" "_set" "0" "_lock" "guard" "")',
    '(foreach p (dictsearch (namedobjdict) "ACAD_LAYOUT") '
    '(if (and (= 3 (car p)) (/= (cdr p) "Model")) (progn (setvar "CTAB" (cdr p)) ' + DIM + ')))',
]
PROTECTED = [
    DIM,
    """(command-s "_.-BLOCK" "NEST" "_non" '(0 0) (entlast) "")""",
    """(command-s "_.-INSERT" "NEST" "_non" '(100 60) 1 1 0)""",
    '(command-s "_.-LAYER" "_make" "hidden" "")',
    DIM,
    '(command-s "_.-LAYER" "_set" "0" "_off" "hidden" "")',
    '(command-s "_.-LAYER" "_make" "ice" "")',
    DIM,
    '(command-s "_.-LAYER" "_set" "0" "_freeze" "ice" "")',
    '(command-s "_.-DIMSTYLE" "_Restore" "Annotative")',
    DIM,
]


@unittest.skipUnless(TEMPLATE, "Set DWG_COMPAT_TEST_DWT to a trusted stock acadiso.dwt")
class AutoCADTests(unittest.TestCase):
    def drawing(self, commands):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.engine = dc.find_engine()
        shutil.copyfile(TEMPLATE, root / "seed.dwg")
        dc.core(self.engine, root / "seed.dwg", "fixture",
                commands + ["_.SAVEAS", "2013", "sample.dwg"])
        return (root / "sample.dwg").rename(root / "回归 测试.dwg")

    def test_formats_and_layouts(self):
        src = self.drawing(SPACES)
        before = dc.digest(src)
        for version, tag in zip(dc.FORMATS, ("", "_02", "_03")):
            with self.subTest(version=version):
                result = dc.convert(self.engine, dc.lisp(), src, version=version)
                self.assertEqual(result["by_type"], {"DIMENSION": 3, "MULTILEADER": 1})
                self.assertEqual(result["spaces"], 3)
                self.assertEqual(result["skip_reasons"], {"layer": 1})
                self.assertEqual(Path(result["file"]).name, f"回归 测试_兼容{tag}.dwg")
                self.assertEqual(before, dc.digest(src))

    def test_protected(self):
        src = self.drawing(PROTECTED)
        result = dc.convert(self.engine, dc.lisp(), src)
        self.assertEqual(result["skip_reasons"], {"annotative": 1, "layer": 2})
        self.assertEqual(result["nested_annotations"], 1)
        self.assertEqual(result["converted"], 0)

    @staticmethod
    def pair(x, offset=9, y=60, linked=True, rotate=False):
        ref = "(cons 340 frame)" if linked else ""
        axis = "0.0 1.0" if rotate else "1.0 0.0"
        return [
            '(setq ds (getvar "DIMSTYLE"))',
            """(entmake (list '(0 . "TOLERANCE") '(100 . "AcDbEntity") '(100 . "AcDbFcf") """
            f"""(cons 3 ds) '(10 {x}.0 60.0 0.0) """ +
            r"""'(1 . "{\\Fgdt;b}%%v0.1%%vA") '(210 0.0 0.0 1.0) """ + f"""'(11 {axis} 0.0)))""",
            "(setq frame (entlast))",
            """(entmake (list '(0 . "LEADER") '(100 . "AcDbEntity") '(100 . "AcDbLeader") """
            """(cons 3 ds) '(71 . 1) '(72 . 0) '(73 . 1) '(74 . 1) '(75 . 0) '(76 . 2) """
            f"""'(10 {x-32}.0 31.0 0.0) '(10 {x-offset}.0 {y}.0 0.0) {ref} """
            """'(210 0.0 0.0 1.0) '(211 1.0 0.0 0.0) '(212 0.0 0.0 0.0) '(213 0.0 0.0 0.0)))""",
        ]

    def test_tolerance_links(self):
        commands = self.pair(60, 0) + self.pair(140) + self.pair(220, linked=False)
        src = self.drawing(commands)
        original = dc.digest(src)
        result = dc.convert(self.engine, dc.lisp(), src)
        self.assertEqual(dc.digest(src), original)
        self.assertEqual(result["counts"]["TOLERANCE"], 3)
        self.assertEqual(result["by_type"], {"LEADER": 2})
        self.assertEqual(result["counts"]["LEADER"], 1)
        self.assertEqual(len(result["frame_repairs"]), 1, result)
        self.assertEqual(len(result["frame_checks"]["offset"]), 0)
        self.assertEqual(len(result["frame_checks"]["unlinked"]), 1)
        self.assertTrue(any("未自动接线" in msg for msg in dc.warnings_for(result)))
        self.assertEqual(list(map(float, next(iter(result["frame_repairs"].values()))["points"].split()))[:4],
                         [108, 31, 140, 60])

    def test_tolerance_oblique_across_versions(self):
        src = self.drawing(self.pair(100, y=56))
        for version in dc.FORMATS:
            with self.subTest(version=version):
                result = dc.convert(self.engine, dc.lisp(), src, version=version, lineweights="preserve")
                self.assertEqual(len(result["frame_repairs"]), 1, result)
                points = next(iter(result["frame_repairs"].values()))["points"]
                ax, ay, bx, by, x, y = map(float, points.split())
                self.assertEqual((ax, ay, bx, by, y), (68, 31, 100, 60, 60))
                self.assertTrue(ax < x < bx)
                self.assertAlmostEqual((x-ax)/(y-ay), (93.5-68)/(56-31))

    def test_unsafe_tolerance_links(self):
        commands = self.pair(60, rotate=True) + self.pair(140, -10) + self.pair(220, 28)
        commands += self.pair(300)
        commands += [self.pair(300)[-1].replace("268.0 31.0", "268.0 89.0")]
        commands += ['(command-s "_.-LAYER" "_make" "guard" "")', *self.pair(380),
                     '(command-s "_.-LAYER" "_set" "0" "_lock" "guard" "")']
        src = self.drawing(commands)
        result = dc.convert(self.engine, dc.lisp(), src)
        self.assertFalse(result["frame_repairs"])
        self.assertEqual(result["counts"]["LEADER"], 6)
        self.assertEqual(result["counts"]["TOLERANCE"], 5)
        self.assertEqual(len(result["frame_checks"]["offset"]), 3, result)
        self.assertEqual(len(result["frame_checks"]["protected"]), 1)
        self.assertEqual(len(result["frame_checks"]["shared"]), 2)

    def test_no_annotations(self):
        src = self.drawing(["""(command-s "_.CIRCLE" "_non" '(0 0) 10)"""])
        result = dc.convert(self.engine, dc.lisp(), src)
        self.assertEqual(result["spaces"], 0)
        self.assertEqual(result["counts"]["CIRCLE"], 1)
        self.assertEqual(result["converted"], 0)
        self.assertEqual(result["lineweights"]["mode"], "preserve")

    EDGE = """(entmake '((0 . "LINE") (8 . "0") (6 . "Continuous") (62 . 7) (370 . 25) (10 0 0 0) (11 100 0 0)))"""
    MARK = [
        """(command-s "_.CIRCLE" "_non" '(0 0) 10)""",
        """(command-s "_.-BLOCK" "sw_note_inner" "_non" '(0 0) (entlast) "")""",
        """(command-s "_.-INSERT" "sw_note_inner" "_non" '(5 5) 1 1 0)""",
    ]

    def check_auto(self, src, status, thick=0):
        result = dc.convert(self.engine, dc.lisp(), src)
        self.assertEqual(result["lineweight_status"], status)
        self.assertEqual(result["lineweights"]["thick"], thick)
        if not thick:
            self.assertEqual(result["lineweights"]["thin"], 0)
            self.assertIn("保留原线宽", dc.weight_notice(result))
            self.assertIn(dc.weight_notice(result), list(dc.warnings_for(result)))
        return result

    def test_nested_markers_and_separate_layouts(self):
        cmds = list(self.MARK)
        for name in ("Title", "Frame", "Sheet"):
            cmds += [
                f"""(command-s "_.-BLOCK" "{name}" "_non" '(0 0) (entlast) "")""",
                f"""(command-s "_.-INSERT" "{name}" "_non" '(5 5) 1 1 0)""",
            ]
        cmds += [
            """(command-s "_.-INSERT" "Sheet" "_non" '(50 50) 1 1 0)""",
            self.EDGE, self.EDGE.replace('(6 . "Continuous")', ''), DIM,
            '(foreach p (dictsearch (namedobjdict) "ACAD_LAYOUT") '
            '(if (and (= 3 (car p)) (/= (cdr p) "Model")) (progn (setvar "CTAB" (cdr p)) '
            '(command-s "_.PSPACE") ' + self.EDGE + ')))',
            '(setvar "TILEMODE" 1)',
        ]
        src = self.drawing(cmds)
        result = self.check_auto(src, "matched", 2)
        self.assertGreater(result["lineweights"]["thin"], 0)
        log = dc.core(self.engine, Path(result["file"]), "scope", [
            r"""(setq s (ssget "_X" '((0 . "LINE") (370 . 25))))""",
            r"""(princ (strcat "\nUNTOUCHED " (itoa (if s (sslength s) 0)) "\n"))""",
        ])
        self.assertEqual(dc.record(log, r"UNTOUCHED (\d+)"), "2")
        keep = dc.convert(self.engine, dc.lisp(), src, lineweights="preserve")
        self.assertEqual(keep["lineweight_status"], "manual")
        self.assertIsNone(dc.weight_notice(keep))

    def test_unused_marker(self):
        self.check_auto(self.drawing(self.MARK[:-1] + [self.EDGE, DIM]), "unrecognized")

    def test_hidden_marker(self):
        src = self.drawing(self.MARK[:-1] + [
            '(command-s "_.-LAYER" "_make" "hidden" "")', self.MARK[-1],
            '(command-s "_.-LAYER" "_set" "0" "_off" "hidden" "")', self.EDGE, DIM])
        self.check_auto(src, "unrecognized")

    def test_no_matching_edges(self):
        src = self.drawing(self.MARK + [
            self.EDGE.replace('(370 . 25)', '(370 . 50)'),
            self.EDGE.replace('(62 . 7)', '(62 . 2)'), DIM])
        self.check_auto(src, "noedges")

    def test_locked_outline(self):
        src = self.drawing(self.MARK + [self.EDGE, DIM,
            '(command-s "_.-LAYER" "_make" "current" "_lock" "0" "")'])
        self.check_auto(src, "protected")

    def test_lineweights(self):
        edge = self.EDGE
        src = self.drawing([
            '(setvar "LWDISPLAY" 0)',
            """(command-s "_.CIRCLE" "_non" '(0 0) 10)""",
            """(command-s "_.-BLOCK" "SW_NOTE_TEST" "_non" '(0 0) (entlast) "")""",
            """(command-s "_.-INSERT" "SW_NOTE_TEST" "_non" '(100 60) 1 1 0)""",
            edge, edge.replace("(370 . 25)", "(370 . 35)"),
            edge.replace("(370 . 25)", "(370 . 50)"),
            edge.replace("(370 . 25)", "(370 . 18)"),
            '(command-s "_.-LAYER" "_make" "frame" "")',
            edge.replace('(8 . "0")', '(8 . "frame")'),
            '(command-s "_.-LAYER" "_set" "0" "")', DIM,
        ])
        for version in dc.FORMATS:
            result = dc.convert(self.engine, dc.lisp(), src, version=version)
            self.assertEqual(result["lineweights"]["thick"], 1)
            self.assertGreater(result["lineweights"]["thin"], 1)
            self.assertIn("0.35 mm", dc.summary(dict(result, warnings=[])))
            self.assert_edge_widths(result, 2)
        keep = dc.convert(self.engine, dc.lisp(), src, lineweights="preserve")
        self.assertEqual(keep["lineweights"], {"mode": "preserve", "thick": 0, "thin": 0})
        self.assert_edge_widths(keep, 1)

    def assert_edge_widths(self, result, expected35):
        # Check the destination independently, including original 0.35 and 0.50 lines.
        lines = [r"""(foreach w '(35 50) (setq s (ssget "_X" (list '(0 . "LINE") '(8 . "0") (cons 370 w)))) (princ (strcat "\nWIDTH" (itoa w) " " (itoa (if s (sslength s) 0)) "\n")))"""]
        log = dc.core(self.engine, Path(result["file"]), "inspect", lines)
        self.assertEqual(int(dc.record(log, r"WIDTH35 (\d+)")), expected35)
        self.assertEqual(int(dc.record(log, r"WIDTH50 (\d+)")), 1)


if __name__ == "__main__":
    unittest.main()
