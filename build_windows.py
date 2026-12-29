"""Build both windowed launchers in a temporary directory using a clean x64 venv."""
import hashlib
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import dwg_compat as dc

if os.environ.get("DWG_EXB_READER"):
    sys.path.insert(0, os.environ["DWG_EXB_READER"])


def build_exe(stage, name, mode):
    entry = stage / (mode + ".py")
    entry.write_text(
        "import sys\nimport dwg_compat\n"
        f"raise SystemExit(dwg_compat.main(['--lineweights', '{mode}', '--', *sys.argv[1:]]))\n",
        encoding="utf-8")
    subprocess.run([
        sys.executable, "-I", "-m", "PyInstaller", "--onedir", "--windowed",
        "--log-level", "WARN", "--noupx", "--name", name, "--paths", str(ROOT),
        "--paths", str(distribution("ezexb").locate_file("")), "--hidden-import", "ezexb._core",
        "--add-data", str(ROOT / "dwg_compat.lsp") + os.pathsep + ".",
        "--exclude-module", "_hashlib", "--exclude-module", "ssl",
        "--exclude-module", "_ssl", str(entry)
    ], cwd=stage, check=True)
    return stage / "dist" / name


def manifest(folder):
    result = {}
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        if path.name == "base_library.zip":
            with ZipFile(path) as lib:
                result[path.relative_to(folder)] = {i.filename: i.CRC for i in lib.infolist()}
        else:
            result[path.relative_to(folder)] = dc.digest(path)
    return result


def build():
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Build on Windows x64 using 64-bit Python.")
    dc.lisp()
    if distribution("ezexb").version != "0.3.5":
        raise SystemExit("Install ezexb==0.3.5 before building.")
    target = ROOT / "dist" / dc.VERSION
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        auto = build_exe(stage, dc.NAME, "auto")
        keep = build_exe(stage, "保留原线宽", "preserve")
        if manifest(auto / "_internal") != manifest(keep / "_internal"):
            raise RuntimeError("Launcher runtime files differ. Do not mix bundles.")
        shutil.copy2(keep / "保留原线宽.exe", auto)
        for name in ("LICENSE", "使用说明.txt"):
            shutil.copy2(ROOT / name, auto)
        licenses = auto / "licenses"
        licenses.mkdir()
        reader = distribution("ezexb")
        notice = next(x for x in reader.files if x.name == "LICENSE" and "licenses" in x.parts)
        shutil.copy2(reader.locate_file(notice), licenses / "ezexb.txt")
        base = Path(sys.base_prefix)
        shutil.copy2(base / "LICENSE.txt", licenses / "Python.txt")
        shutil.copy2(base / "tcl/tk8.6/license.terms", licenses / "Tcl-Tk.txt")
        pyinstaller = distribution("pyinstaller")
        notice = next(x for x in pyinstaller.files if x.name == "COPYING.txt")
        shutil.copy2(pyinstaller.locate_file(notice), licenses / "PyInstaller.txt")
        archive = target / "dwg-compat-windows-x64.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=9) as z:
            for path in sorted(auto.rglob("*")):
                if path.is_file():
                    z.write(path, Path("DWG-Compat") / path.relative_to(auto))
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        (target / "SHA256SUMS.txt").write_bytes(f"{checksum}  {archive.name}\n".encode("ascii"))
        print(archive.name, checksum)


if __name__ == "__main__":
    build()
