"""Offline regression tests. No AutoCAD, COM or customer drawings needed."""
from pathlib import Path
from types import SimpleNamespace
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dwg_compat as dc


def inventory(prefix="CXCOUNT", **values):
    return "".join(f"{prefix} {name} {values.get(name, 0)}\n" for name in dc.TYPES)


BEFORE = inventory("DCBEFORE", DIMENSION=1, TOLERANCE=2) + "DCORIGTAB 布局1\nDCORIGUNITS 4\n"
AFTER = inventory(LINE=4, TOLERANCE=2) + "DCTAB 布局1\nDCUNITS 4\n"
ITEMS = "DCITEM done DIMENSION\nDCTOTAL 1 1\nDCDEPS 0 0 0 0\nDCSTYLE preserve\nDCAUTO unrecognized 0\n"
AFTER += "DCLWOK 0 1\n"
LOG = BEFORE + ITEMS + AFTER


class Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.src = self.root / "样件 A.DWG"
        self.src.write_bytes(b"AC1015" + bytes(2050))

    def test_lineweight_feedback(self):
        import desktop
        for reason, count, text in (("unrecognized", 0, "SW 标记"),
                                    ("noedges", 0, "匹配的轮廓线"),
                                    ("protected", 1, "受保护"),
                                    ("manual", 0, "按选择"),
                                    ("matched", 3, "已加粗 2 条")):
            matched = reason == "matched"
            weights = dict(mode="sw" if matched else "preserve", thick=2 if matched else 0, thin=1 if matched else 0)
            request = "preserve" if reason == "manual" else "auto"
            result, skipped = dc.weight_status(f"DCAUTO {reason} {count}\n", weights, request)
            item = dict(lineweights=weights, lineweight_status=result, weight_exclusions=skipped,
                        file="abc.dwg", format="2013", converted=0, skipped=0, frame_repairs=[], frame_checks={})
            notice = dc.weight_notice(item)
            item["warnings"] = [notice] if notice else []
            self.assertIn(text, desktop.result_status(item))
            self.assertEqual(bool(notice), reason != "manual")
            if notice:
                self.assertEqual(dc.summary(item).count(notice), 1)
                self.assertNotIn("已按选择", dc.summary(item))
            if matched:
                self.assertEqual(skipped, 1)
                self.assertIn("0.35 mm", dc.summary(item))
        self.assertEqual(desktop.result_status(dict(quick=True, warnings=[])), "已通过校验")

    def test_inconsistent_weight_status(self):
        for line in ("", "matched 1", "manual 0", "unrecognized 1", "protected 0"):
            with self.assertRaises(RuntimeError):
                dc.weight_status(f"DCAUTO {line}\n", dict(mode="preserve", thick=0), "auto")

    def test_driver(self):
        forms = dc.lisp()
        self.assertTrue(all(x.startswith("(defun ") and x.count("(") == x.count(")") for x in forms))
        shutil.copyfile(dc.HERE / "dwg_compat.lsp", self.root / "dwg_compat.lsp")
        with patch.object(dc, "HERE", self.root):
            with (self.root / "dwg_compat.lsp").open("ab") as stream:
                stream.write(b"; changed")
            with self.assertRaises(RuntimeError):
                dc.lisp()

    def test_reject_copies(self):
        for name in ("A_CAXA_02", "B_compat", "B_Compat_2", "C_兼容", "D_兼容_100"):
            path = self.root / (name + ".dwg")
            path.touch()
            with self.assertRaises(ValueError):
                dc.validate_source(path)
        self.assertEqual(dc.validate_source(self.src), self.src)

    def test_nonoverwriting(self):
        for suffix in ("_兼容", "_兼容_02", "_兼容_03"):
            dest = dc.publish(self.src, self.src)
            self.assertEqual(dest.name, "样件 A" + suffix + ".dwg")
            self.assertEqual(dest.read_bytes(), self.src.read_bytes())
            dest.write_bytes(b"existing")
        self.assertEqual((self.root / "样件 A_兼容.dwg").read_bytes(), b"existing")
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_bad_header(self):
        self.src.write_bytes(b"AC10xx")
        with patch.object(dc, "core") as engine, self.assertRaises(RuntimeError):
            dc.convert(None, [], self.src)
        engine.assert_not_called()

    def test_conversion_and_fail_fast(self):
        def core(engine, dwg, name, lines):
            if name == "convert":
                self.assertNotEqual(dwg, self.src)
                (dwg.parent / "result.dwg").write_bytes(b"AC1027" + bytes(2048))
                return LOG
            return AFTER

        args = SimpleNamespace(sw_project=None, format="2013", lineweights="auto")
        result = dict(outputs=[], error=None)
        original = dc.digest(self.src)
        with patch.object(dc, "core", side_effect=core) as mock:
            dc.run_batch(args, [self.src, self.src, self.root / "missing", self.root / "more"],
                         None, [], result)
        self.assertEqual(mock.call_count, 2)
        self.assertEqual(len(result["outputs"]), 1)
        self.assertIn("missing", result["error"])
        self.assertEqual(original, dc.digest(self.src))

    def test_incomplete_inventory(self):
        for bad in (AFTER + "CXCOUNT ARC 0\n", AFTER.replace("CXCOUNT ARC", "ABSENT")):
            with self.assertRaises(RuntimeError):
                dc.counts(bad)

    def test_no_silent_loss(self):
        for bad in (AFTER.replace("TOLERANCE 2", "TOLERANCE 1"),
                    AFTER.replace("布局1", "Model"), AFTER.replace("UNITS 4", "UNITS 0")):
            with self.assertRaises(RuntimeError):
                dc.verify_drawing(BEFORE + ITEMS + bad, bad, dc.conversion_report(LOG))
            with self.assertRaises(RuntimeError):
                dc.verify_drawing(LOG, bad, dc.conversion_report(LOG))

    def test_failed_explosion(self):
        for bad in (ITEMS.replace("done", "empty"), ITEMS.replace("DCTOTAL 1", "DCTOTAL 2"),
                    ITEMS.replace("done", "space"), ITEMS + ITEMS):
            with self.assertRaises(RuntimeError):
                dc.conversion_report(bad)

    def test_dependency_notices(self):
        report = dc.conversion_report("DCITEM layer DIMENSION\nDCITEM annotative MULTILEADER\n"
                                      "DCTOTAL 2 1\nDCDEPS 1 3 2 1\n")
        report.update(counts=dc.counts(AFTER), units=0, sw_dirty=False)
        warnings = " ".join(dc.warnings_for(report))
        for name in ("图层", "注释性", "外部参照", "SHX", "块定义", "插入单位"):
            self.assertIn(name, warnings)

    def test_weight_verification(self):
        lines, weights = dc.weight_checks("DCSTYLE sw\nDCSET 1A 35\nDCSET FF 18\n")
        self.assertIn('("1A" . 35)', lines[1])
        self.assertIn('("FF" . 18)', lines[1])
        dc.verify_weights("DCLWOK 2 1", weights)
        for wrong in ("DCLWOK 1 1", "DCLWOK 2 0", "DCLWOK 0 0"):
            with self.assertRaises(RuntimeError):
                dc.verify_weights(wrong, weights)

    def test_weight_errors(self):
        for bad in ("DCSTYLE sw\nDCFAILED\n", "DCSTYLE preserve\nDCSET FF 35\n",
                    "DCSTYLE sw\nDCSET 1A 18\nDCSET 1A 35\n", "DCSTYLE sw\nDCSET * 18\n",
                    "DCSTYLE sw\nDCSET 1A 50\n"):
            with self.assertRaises(RuntimeError):
                dc.weight_checks(bad)

    def test_verified_frame_endpoints(self):
        log = ITEMS.replace("DIMENSION", "LEADER") + "DCFIX 2AA 2BB 2CC 2DD 68 31 100 60 97.58 60\n"
        repairs = dc.conversion_report(log)["frame_repairs"]
        self.assertIn('"2AA" "2BB" "2CC" "2DD"', dc.frame_checks([], repairs)[0])
        joined = "DCJOIN 2AA 68 31 100 60 97.58 60\n"
        dc.verify_frames(joined, repairs)
        for bad in ("", joined * 2, joined.replace("68", "69"), joined.replace("100", "101"),
                    joined.replace("97.58", "95"), joined.replace("2AA", "2AB")):
            with self.assertRaises(RuntimeError):
                dc.verify_frames(bad, repairs)

    def test_inconsistent_repair_status(self):
        ok = ITEMS.replace("DIMENSION", "LEADER")
        fix = "DCFIX AB CD EF 11 68 31 100 60 97.58 60\n"
        for bad in (fix * 2, fix + "DCFRAME shared AB\n", "DCREPAIRFAILED\n",
                    "DCFIX AB CD\n", "DCFRAME unlinked AB\n" * 2):
            with self.assertRaises(RuntimeError):
                dc.conversion_report(ok + bad)

    def test_frame_summary(self):
        result = dc.conversion_report(
            "DCITEM done LEADER\nDCITEM frame LEADER\nDCTOTAL 2 1\nDCDEPS 0 0 0 0\n"
            "DCFIX AB CD EF 11 68 31 100 60 97.58 60\nDCFRAME unlinked 123\n")
        result.update(counts=dc.counts(AFTER), units=4, sw_dirty=False, file="sample.dwg",
                      format="2013", lineweights={"mode": "preserve"})
        result["warnings"] = list(dc.warnings_for(result))
        message = dc.summary(result)
        for text in ("重开核验 1 处", "待核对 1 处", "缺少有效的关联框", "AB", "123"):
            self.assertIn(text, message)

    def test_modified_source(self):
        def core(engine, dwg, name, lines):
            if name == "convert":
                (dwg.parent / "result.dwg").write_bytes(b"AC1027" + bytes(2048))
                return LOG
            self.src.write_bytes(b"AC1015" + bytes(2049))
            return AFTER

        with patch.object(dc, "core", side_effect=core), self.assertRaisesRegex(RuntimeError, "原图有变化"):
            dc.convert(None, [], self.src)
        self.assertEqual(list(self.root.iterdir()), [self.src])


if __name__ == "__main__":
    unittest.main()
