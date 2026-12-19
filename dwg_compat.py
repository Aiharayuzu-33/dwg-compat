"""DWG Compat. Windows desktop batch converter, with optional SolidWorks input."""
import argparse
from collections import Counter
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "DWG 通用兼容转换工具"
VERSION = "0.4.1"
OUTLINE_WEIGHT = 35  # DWG lineweight in hundredths of a millimetre
SUFFIX = "_兼容"
FORMATS = {"2013": "AC1027", "2010": "AC1024", "2007": "AC1021"}
HERE = Path(__file__).resolve().parent
LSP_SHA = "d473bc7878e86d7e06bb7a29b0780e85dafb566fcae99b144186a40db1de9294"
ENGINE = "accoreconsole.exe"


def engine_paths():
    import winreg

    def keys(key):
        index = 0
        while True:
            try:
                yield winreg.EnumKey(key, index)
            except OSError:
                break
            index += 1

    def open_key(root, name):
        return winreg.OpenKey(root, name, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)

    try:
        with open_key(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Autodesk\AutoCAD") as root:
            for version in sorted(keys(root), reverse=True):
                try:
                    with open_key(root, version) as v:
                        for product in keys(v):
                            try:
                                with open_key(v, product) as p:
                                    folder = winreg.QueryValueEx(p, "AcadLocation")[0]
                                if folder:
                                    yield Path(folder) / ENGINE
                            except OSError:
                                continue
                except OSError:
                    continue
    except OSError:
        pass
    program_files = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
    if program_files:
        yield from sorted((Path(program_files) / "Autodesk").glob("AutoCAD 20??/" + ENGINE), reverse=True)


def find_engine():
    if os.name != "nt":
        raise RuntimeError("本工具需要 Windows 和已授权的 AutoCAD 后台引擎。")
    override = os.environ.get("DWG_COMPAT_CORE")
    for path in ([Path(override)] if override else engine_paths()):
        if path.is_absolute() and path.name.lower() == ENGINE and path.is_file():
            return path
    raise RuntimeError("未找到 AutoCAD 后台引擎。请确认已安装并激活 AutoCAD。\n"
                       "如安装位置特殊，请将用户环境变量 DWG_COMPAT_CORE 设为 accoreconsole.exe 的完整路径，"
                       "再重新打开工具。详见《使用说明》。")


def lisp():
    data = (HERE / "dwg_compat.lsp").read_bytes().replace(b"\r\n", b"\n").rstrip()
    if hashlib.sha256(data).hexdigest() != LSP_SHA:
        raise RuntimeError("dwg_compat.lsp 内容与当前版本不一致，请核对来源。")
    forms = []
    for line in data.decode("ascii").splitlines():
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        if line.startswith("("):
            forms.append(line)
        else:
            forms[-1] += " " + line.strip()
    return forms


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.digest()


TYPES = (
    "LINE ARC CIRCLE SOLID DIMENSION LEADER MULTILEADER TOLERANCE TEXT MTEXT "
    "LWPOLYLINE POLYLINE ELLIPSE SPLINE INSERT HATCH POINT REGION 3DSOLID "
    "ACAD_TABLE ACAD_PROXY_ENTITY IMAGE PDFUNDERLAY DGNUNDERLAY DWFUNDERLAY "
    "WIPEOUT OLE2FRAME VIEWPORT"
).split()
REPORT = [
    r'(defun cxcount (k / s) (setq s (ssget "_X" (list (cons 0 k)))) (princ (strcat "\nCXCOUNT " k " " (itoa (if s (sslength s) 0)) "\n")))',
    '(foreach k \'(' + ' '.join('"' + k + '"' for k in TYPES) + ') (cxcount k))',
    r'(princ (strcat "\nDCTAB " (getvar "CTAB") "\n"))',
    r'(princ (strcat "\nDCUNITS " (itoa (getvar "INSUNITS")) "\n"))',
]


def record(log, pattern):
    rows = re.findall("^" + pattern + "$", log, re.M)
    if len(rows) != 1:
        raise RuntimeError("后台检查记录缺失或重复，未生成副本。")
    return rows[0]


def conversion_report(log):
    total, spaces = map(int, record(log, r"DCTOTAL (\d+) (\d+)"))
    items = re.findall(r"^DCITEM (\w+) (\w+)$", log, re.M)
    if total != len(items) or any(reason in {"space", "missing", "empty"} for reason, _ in items):
        raise RuntimeError("空间切换或标注分解检查未通过，未生成副本。")
    done = Counter(kind for reason, kind in items if reason == "done")
    frames = {k: [] for k in ("offset", "unlinked", "protected", "shared", "geometry")}
    for kind, handle in re.findall(r"^DCFRAME (\w+) ([A-Fa-f0-9]+)$", log, re.M):
        if kind not in frames:
            raise RuntimeError("未知的公差引线检查记录，未生成副本。")
        frames[kind].append(handle)
    pending = [handle for handles in frames.values() for handle in handles]
    if len(set(pending)) != log.count("\nDCFRAME "):
        raise RuntimeError("公差引线检查记录不完整，未生成副本。")
    repairs = {}
    for row in re.findall(r"^DCFIX (.+)$", log, re.M):
        fields = row.split()
        if len(fields) != 10 or not all(re.fullmatch("[A-Fa-f0-9]+", s) for s in fields[:4]):
            raise RuntimeError("公差接线记录格式异常，未生成副本。")
        key, line, box, arrow = fields[:4]
        repairs[key] = dict(line=line, frame=box, arrow=arrow, points=" ".join(fields[4:]))
    if ("\nDCREPAIRFAILED\n" in log or len(repairs) != log.count("\nDCFIX ")
            or len(repairs) > done["LEADER"] or len({r["frame"] for r in repairs.values()}) != len(repairs)
            or any(key in repairs for key in pending)):
        raise RuntimeError("公差接线检查失败，未生成副本。")
    skipped = Counter(reason for reason, _ in items if reason != "done")
    refs, shx, missing, nested = map(int, record(log, r"DCDEPS (\d+) (\d+) (\d+) (\d+)"))
    return dict(converted=sum(done.values()), skipped=sum(skipped.values()), spaces=spaces,
                by_type=dict(done), skip_reasons=dict(skipped), xrefs=refs,
                shx_references=shx, missing_shx=missing, nested_annotations=nested,
                frame_checks=frames, frame_repairs=repairs)


def frame_checks(code, repairs):
    if not repairs:
        return []
    return code + [f"""(dc:recheck "{key}" "{r['line']}" "{r['frame']}" "{r['arrow']}")"""
                   for key, r in repairs.items()]


def verify_frames(log, repairs):
    rows = re.findall(r"^DCJOIN ([A-Fa-f0-9]+) (.+)$", log, re.M)
    if len(rows) != len(repairs) or dict(rows) != {k: v["points"] for k, v in repairs.items()}:
        raise RuntimeError("重开后无法确认公差接点、折点或箭头位置，未生成副本。")


def export_active(dest, project):
    if not project.is_absolute() or not (project / ".agents/skills/solidworks/scripts/sw_runtime.py").is_file():
        raise RuntimeError("请为 --sw-project 指定已配置 solidworks Skill 的可信项目绝对路径。")
    sys.path[:0] = [str(project / ".deps"), str(project / ".agents/skills/solidworks/scripts")]
    import sw_preflight
    pc, _, var = sw_preflight.import_com_dependencies(allow_install=False)
    import sw_runtime, sw_connect
    rd = sw_connect.get_com_member
    app, _ = sw_runtime.attach(33, early_binding=False)
    doc = rd(app, "ActiveDoc")
    if doc is None:
        raise RuntimeError("请先在 SW 2025 中打开已保存的工程图。")
    path = Path(rd(doc, "GetPathName") or "")
    if path.suffix.lower() != ".slddrw" or not path.is_file() or rd(doc, "GetSaveFlag"):
        raise RuntimeError("请切到目标工程图并先保存改动，再运行。工具不会代你保存原图。")
    if rd(doc, "GetSheetCount") != 1:
        raise RuntimeError("多张图纸请先逐张导出为 DWG，再拖入处理。")
    if rd(doc, "SelectionManager").GetSelectedObjectCount2(-1):
        raise RuntimeError("请在 SW 按 Esc 取消选中，避免导出不完整。")
    if dest.exists() or rd(rd(app, "ActiveDoc"), "GetPathName") != str(path):
        raise RuntimeError("导出目标已存在或活动文档已切换。")
    err, warn = (var(pc.VT_BYREF | pc.VT_I4, 0) for _ in range(2))
    ok = doc.Extension.SaveAs(str(dest), 0, 1, sw_connect.create_empty_dispatch_variant(), err, warn)
    if not ok or err.value or warn.value or not dest.is_file():
        raise RuntimeError(f"SW 导出未通过检查，SaveAs={ok}，错误 {err.value}，警告 {warn.value}。")
    if rd(doc, "GetPathName") != str(path) or rd(rd(app, "ActiveDoc"), "GetPathName") != str(path):
        raise RuntimeError("SW 活动文档或路径发生变化，已停止。")
    return path, bool(rd(doc, "GetSaveFlag"))


def core(engine, dwg, name, lines):
    scr = dwg.parent / (name + ".scr")
    scr.write_text("\n".join(lines + [r'(princ "\nCXFINISH\n")', "_.QUIT", ""]), encoding="ascii")
    # Keep the bundled Python DLL search path out of the external AutoCAD process.
    frozen = getattr(sys, "frozen", False)
    if frozen:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        result = subprocess.run([str(engine), "/i", str(dwg), "/s", str(scr), "/l", "en-US"],
                                cwd=dwg.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=240)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("AutoCAD 后台处理超过 240 秒，已停止。请先单独检查该图纸。") from exc
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
    log = result.stdout.decode("utf-16le", "replace").replace("\r", "")
    failure = re.search(r"^Stopped: (.*)$", log, re.M)
    if failure:
        raise RuntimeError(f"后台引擎停止 {name}，{failure[1]}")
    if result.returncode or "\nCXFINISH\n" not in log:
        raise RuntimeError(f"后台引擎未完成 {name}，返回码 {result.returncode}。\n{log[-400:]}")
    return log


def counts(log, prefix="CXCOUNT"):
    rows = re.findall(r"^" + prefix + r" (\w+) (\d+)$", log, re.M)
    values = {k: int(v) for k, v in rows}
    if len(rows) != len(TYPES) or set(values) != set(TYPES):
        raise RuntimeError("图元检查记录不完整。")
    return values


def verify_drawing(log, verify, report):
    before = counts(log, "DCBEFORE")
    after = counts(verify)
    if counts(log) != after:
        raise RuntimeError("保存后重开图元数量不一致，未生成副本。")
    for kind, original in before.items():
        if after[kind] < original - report["by_type"].get(kind, 0):
            raise RuntimeError(f"检测到 {kind} 图元意外减少，未生成副本。")
    for key in ("TAB", "UNITS"):
        original = record(log, rf"DCORIG{key} (.+)")
        if original != record(log, rf"DC{key} (.+)") or original != record(verify, rf"DC{key} (.+)"):
            raise RuntimeError("活动布局或插入单位发生变化，未生成副本。")
    return after


def publish(out, path):
    # Move a verified, fully written file into place. Windows rename refuses collisions.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="~cx_", suffix=".tmp", delete=False) as stream:
        pending = Path(stream.name)
    try:
        shutil.copyfile(out, pending)
        if digest(pending) != digest(out):
            raise RuntimeError("目标文件复制校验未通过。")
        for n in range(1, 10000):
            tag = "" if n == 1 else f"_{n:02d}"
            dest = path.with_name(path.stem + SUFFIX + tag + ".dwg")
            if dest.exists():
                continue
            try:
                pending.rename(dest)
                return dest
            except FileExistsError:
                continue
        raise RuntimeError("目标文件名已占用。")
    finally:
        pending.unlink(missing_ok=True)


def validate_source(source):
    path = Path(source).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".dwg":
        raise ValueError("请拖入原始 DWG 文件。")
    if re.search(r"_(CAXA|compat|兼容)(_\d+)?$", path.stem, re.I):
        raise ValueError("已识别为兼容副本，请选择原始 DWG。")
    return path


def weight_checks(log):
    mode = record(log, r"DCSTYLE (sw|preserve)")
    rows = re.findall(rf"^DCSET ([0-9A-Fa-f]+) (18|{OUTLINE_WEIGHT})$", log, re.M)
    if ("\nDCFAILED\n" in log or len(rows) != len(dict(rows))
            or len(rows) != log.count("\nDCSET ") or (rows and mode != "sw")):
        raise RuntimeError("线宽写入检查失败，未生成副本。")
    checks = ["(setq dcok 0)"]
    for i in range(0, len(rows), 48):
        pairs = " ".join(f'("{handle}" . {width})' for handle, width in rows[i:i + 48])
        checks.append(f"(foreach p '({pairs}) "
                      "(if (and (setq e (handent (car p))) (= (cdr (assoc 370 (entget e))) (cdr p))) "
                      "(setq dcok (1+ dcok))))")
    checks.append(r'(princ (strcat "\nDCLWOK " (itoa dcok) " " (itoa (getvar "LWDISPLAY")) "\n"))')
    weights = Counter(w for _, w in rows)
    return checks, dict(mode=mode, thick=weights[str(OUTLINE_WEIGHT)], thin=weights["18"])


def verify_weights(log, weights):
    verified, display = map(int, record(log, r"DCLWOK (\d+) ([01])"))
    if display != 1 or verified != weights["thick"] + weights["thin"]:
        raise RuntimeError("重开后线宽或线宽显示状态不符，未生成副本。")


def convert(engine, code, source=None, project=None, version="2013", lineweights="auto"):
    expected = FORMATS[version]
    with tempfile.TemporaryDirectory(prefix="dwgc_") as tmp:
        raw, out = Path(tmp) / "dwgc_working.dwg", Path(tmp) / "result.dwg"
        changed = False
        if source is None:
            if not project:
                raise ValueError("未指定 DWG 或 SW 项目。")
            path, changed = export_active(raw, project)
        else:
            path = validate_source(source)
            before = path.stat()
            shutil.copyfile(path, raw)
            current = path.stat()
            if (before.st_size, before.st_mtime_ns) != (current.st_size, current.st_mtime_ns):
                raise RuntimeError("复制期间原图有变化，请等待文件保存完成。")
        with raw.open("rb") as f:
            header = f.read(6).decode("ascii", errors="replace")
        if not re.fullmatch(r"AC10[0-9]{2}", header):
            raise RuntimeError("输入文件缺少有效 DWG 文件头。")
        initial = [s.replace("CXCOUNT", "DCBEFORE").replace("DCTAB", "DCORIGTAB")
                   .replace("DCUNITS", "DCORIGUNITS") for s in REPORT]
        driver = "(dc:convert T)" if lineweights == "auto" else "(dc:convert nil)"
        log = core(engine, raw, "convert", code + initial + [driver, "(dc:inventory)"] + REPORT +
                   ["_.SAVEAS", version, "result.dwg"])
        if not out.is_file() or out.stat().st_size < 1024:
            raise RuntimeError("未生成完整副本。\n" + log[-400:])
        report = conversion_report(log)
        with out.open("rb") as f:
            if f.read(6) != expected.encode("ascii"):
                raise RuntimeError("输出 DWG 版本校验未通过。")
        checks, weights = weight_checks(log)
        repairs = report["frame_repairs"]
        verify = core(engine, out, "verify", REPORT + checks + frame_checks(code, repairs))
        verify_frames(verify, repairs)
        verify_weights(verify, weights)
        after = verify_drawing(log, verify, report)
        units = int(record(verify, r"DCUNITS (\d+)"))
        if source is not None and digest(path) != digest(raw):
            raise RuntimeError("处理期间原图有变化，请保存完成后重试。")
        dest = publish(out, path)
        return dict(file=str(dest), counts=after, **report, input_version=header, lineweights=weights,
                    output_version=expected, format=version, sw_dirty=changed,
                    active_tab=record(verify, r"DCTAB (.+)"), units=units)


def mode_title(mode):
    return NAME + (" · 保留原线宽" if mode == "preserve" else " · 自动增强")


def choose_files(mode="auto"):
    import tkinter as tk
    from tkinter.filedialog import askopenfilenames
    root = tk.Tk()
    root.withdraw()
    try:
        return askopenfilenames(parent=root, title=mode_title(mode) + " · 选择原始 DWG（可多选）", filetypes=[("DWG", "*.dwg")])
    finally:
        root.destroy()


def warnings_for(item):
    stats = item["counts"]
    frames = item["frame_checks"]
    for kind, message in (("offset", "公差引线接点或走向无法确认"),
                          ("unlinked", "公差引线缺少有效的关联框"),
                          ("protected", "公差框或引线受保护"),
                          ("shared", "多条引线共用一个公差框"),
                          ("geometry", "分解结果无法安全接线")):
        handles = frames[kind]
        if handles:
            sample = "、".join(handles[:5]) + (" 等" if len(handles) > 5 else "")
            yield f"未自动接线 · {len(handles)} 处{message}。请核对原图引线（句柄 {sample}）。"
    if stats["TOLERANCE"] > len(item["frame_repairs"]) and not any(frames.values()):
        yield "图中还有形位公差框，请核对引线是否接到正确的框边。"
    labels = {"layer": "图层受保护或对象不可见", "annotative": "注释性标注",
              "block": "特殊缩放或带属性的块", "refused": "引擎未分解"}
    for reason, count in item["skip_reasons"].items():
        if reason == "frame":
            continue
        yield f"{labels.get(reason, reason)}，保留 {count} 项。"
    if not item["converted"] and not item["skipped"]:
        yield "没有找到可分解的顶层标注，已按指定版本另存。"
    if item["nested_annotations"]:
        yield "块定义内仍有标注，请核对块内箭头和文字。"
    if item["xrefs"] or any(stats[k] for k in ("IMAGE", "PDFUNDERLAY", "DGNUNDERLAY", "DWFUNDERLAY")):
        yield "发现外部参照或底图，请连同依赖文件一起交付并检查相对路径。"
    if item["missing_shx"]:
        yield f"后台找不到 {item['missing_shx']} 处 SHX 字体引用，请核对文字和符号。"
    elif item["shx_references"]:
        yield "文字样式引用 SHX，请确认接收方有相应字体。"
    if stats["ACAD_PROXY_ENTITY"] or stats["OLE2FRAME"] or stats["ACAD_TABLE"]:
        yield "有代理对象、嵌入对象或表格，请在目标软件中检查显示。"
    if stats["WIPEOUT"]:
        yield "有遮罩，请核对打印时的遮挡顺序。"
    if stats["SPLINE"] or stats["ELLIPSE"]:
        yield "含样条或椭圆，已保留曲线。用于加工前请检查接收软件的轮廓识别。"
    if item["units"] == 0:
        yield "图纸未指定插入单位，请核对实际尺寸与导入比例。"
    if item["sw_dirty"]:
        yield "SW 标记了未保存更改，请核对原图。"


def summary(item):
    lw = item["lineweights"]
    style = (f"SW 线宽已核验 · {OUTLINE_WEIGHT / 100:.2f} mm 共 {lw['thick']} 项，0.18 mm 共 {lw['thin']} 项。"
             if lw["mode"] == "sw" else "保留原线宽，已开启线宽显示。")
    lines = [item["file"], f"DWG {item['format']} · 转换 {item['converted']} 项，"
             f"跳过 {item['skipped']} 项。", style]
    repaired = item["frame_repairs"]
    pending = sum(len(v) for v in item["frame_checks"].values())
    if repaired or pending:
        lines.append(f"公差引线 · 已修复并重开核验 {len(repaired)} 处，待核对 {pending} 处。")
    if repaired:
        handles = "、".join(list(repaired)[:5]) + (" 等" if len(repaired) > 5 else "")
        lines.append(f"已接回的原图引线（句柄 {handles}），交付前请复核箭头所指要素与框边。")
    return "\n".join([*lines, *item["warnings"]])


def run_batch(args, sources, engine, code, result, progress=None):
    unique = {}
    for src in sources:
        unique.setdefault(Path(src).resolve() if src else None, src)
    for index, src in enumerate(unique.values(), 1):
        current = str(src or "SW 当前工程图")
        if progress:
            progress(index, len(unique), Path(current).name)
        try:
            item = convert(engine, code, src, args.sw_project, args.format, args.lineweights)
            item["warnings"] = list(warnings_for(item))
            result["outputs"].append(item)
        except Exception as exc:
            result["error"] = current + "\n" + str(exc)
            break


def result_text(result):
    parts = []
    if result["error"]:
        parts.append("已停止\n" + result["error"])
    if result["outputs"]:
        parts.append(f"已生成并重开校验 {len(result['outputs'])} 份副本。"
                     "请核对箭头、公差和打印预览。修改关联尺寸请用原图。")
        parts.extend(map(summary, result["outputs"]))
    return "\n\n".join(parts)


def desktop_batch(args, sources, engine, code, result):
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    from concurrent.futures import ThreadPoolExecutor
    from queue import SimpleQueue

    window = tk.Tk()
    window.title(mode_title(args.lineweights))
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill="both", expand=True)
    heading = ttk.Label(frame, text="正在准备副本…", font=("Microsoft YaHei UI", 13, "bold"))
    heading.pack(anchor="w")
    detail = ttk.Label(frame, text=f"DWG {args.format}  ·  原件保留，结果写入原图目录", wraplength=540)
    detail.pack(anchor="w", pady=(8, 14))
    bar = ttk.Progressbar(frame, mode="indeterminate", length=540)
    bar.pack(fill="x")
    bar.start()
    updates = SimpleQueue()
    window.protocol("WM_DELETE_WINDOW", window.iconify)

    def poll():
        while not updates.empty():
            index, total, name = updates.get()
            heading.configure(text=f"转换并重开校验   {index} / {total}")
            detail.configure(text=name)
        if not job.done():
            window.after(150, poll)
            return
        try:
            job.result()
        except Exception as exc:
            result["error"] = str(exc)
        bar.stop()
        bar.destroy()
        state = "转换已停止" if result["error"] else "转换完成"
        heading.configure(text=state)
        window.title(state + " · " + mode_title(args.lineweights))
        detail.configure(text=f"DWG {args.format}  ·  {len(result['outputs'])} 份副本通过重开校验")
        panel = ScrolledText(frame, wrap="char", width=68, height=13, padx=10, pady=10,
                             font=("Microsoft YaHei UI", 10), relief="flat")
        panel.insert("1.0", result_text(result))
        panel.configure(state="disabled")
        panel.pack(fill="both", expand=True)
        ttk.Button(frame, text="关闭", command=window.destroy).pack(anchor="e", pady=(14, 0))
        window.protocol("WM_DELETE_WINDOW", window.destroy)
        window.deiconify()

    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(run_batch, args, sources, engine, code, result,
                          lambda *update: updates.put(update))
        window.after(100, poll)
        window.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=NAME)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--check", action="store_true", help="检查引擎路径与 LSP，不启动 CAD")
    parser.add_argument("--json", action="store_true", help="输出 JSON，不弹窗")
    parser.add_argument("--format", choices=FORMATS, default="2013", help="输出 DWG 版本，默认 2013")
    parser.add_argument("--lineweights", choices=("auto", "preserve"), default="auto",
                        help="自动增强匹配的 SW 图纸线宽，或 preserve 保留原线宽")
    parser.add_argument("--sw-project", type=Path, help="从可信项目的 solidworks Skill 导出当前单页工程图")
    parser.add_argument("files", nargs="*", help="原始 DWG，可多选。文件优先于 SW。")
    args = parser.parse_args(argv)
    result = dict(name=NAME, version=VERSION, suffix=SUFFIX, outputs=[], error=None)
    try:
        engine, code = find_engine(), lisp()
        result["engine"] = str(engine)
        if not args.check:
            sources = args.files
            if not sources:
                if args.sw_project:
                    sources = [None]
                elif args.json:
                    raise ValueError("请指定 DWG 路径。")
                else:
                    sources = choose_files(args.lineweights)
                    if not sources:
                        return 0
            if sys.stdout is None and not args.json and sources[0] is not None:
                desktop_batch(args, sources, engine, code, result)
                return int(bool(result["error"]))
            run_batch(args, sources, engine, code, result)
    except Exception as exc:
        result["error"] = str(exc)
    if args.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        text = result_text(result)
        if args.check and not result["error"]:
            text = f"版本 {VERSION}\n已找到 {engine}\nLSP 完整性校验通过。"
        if sys.stdout is None:
            ctypes.windll.user32.MessageBoxW(None, text, mode_title(args.lineweights),
                                           0x10000 | (48 if result["error"] else 64))
        else:
            print(text)
    return int(bool(result["error"]))


if __name__ == "__main__":
    raise SystemExit(main())
