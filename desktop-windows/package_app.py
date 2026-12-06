"""Build a private-data-free Windows installer from this checkout and its runtime."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
roost = (root / "desktop-windows/Desktop.cs").exists()
key = "Roost" if roost else "LectureClassroom"
name = "Roost" if roost else "강의여백"
args = argparse.ArgumentParser()
args.add_argument("--pi", type=Path, required=True)
args.add_argument("--node", type=Path, required=True)
args.add_argument("--iscc", type=Path, required=True)
opts = args.parse_args()
out = root / "output/installer"
out.mkdir(parents=True, exist_ok=True)

def copy_pi(source, modules):
    # Materialize the pnpm dependency graph as ordinary Node module directories.
    installed = {}
    def visit(package, dest):
        package = package.resolve()
        installed[dest] = package
        shutil.copytree(package, dest, ignore=shutil.ignore_patterns("node_modules", ".git"))
        meta = json.loads((package / "package.json").read_text("utf8"))
        for dep in {**meta.get("dependencies", {}), **meta.get("optionalDependencies", {}), **meta.get("peerDependencies", {})}:
            actual = next((d / "node_modules" / dep for d in (package, *package.parents)
                           if (d / "node_modules" / dep / "package.json").is_file()), None)
            if not actual:
                continue
            visible = next((d / "node_modules" / dep for d in (dest, *dest.parents)
                            if d / "node_modules" / dep in installed), None)
            if visible and installed[visible] == actual.resolve():
                continue
            target = dest / "node_modules" / dep if visible else modules / dep
            visit(actual, target)
    visit(source, modules / "@earendil-works/pi-coding-agent")

with tempfile.TemporaryDirectory(prefix="desktop-build-") as work:
    tmp = Path(work)
    files = []
    def add(src, folder="", *, exclude="", rename=""):
        src = Path(src)
        if not src.exists():
            raise FileNotFoundError(src)
        directory = src.is_dir()
        line = f'Source: "{src / "*" if directory else src}"; DestDir: "{{app}}\\{folder}"; Flags: ignoreversion'
        if directory:
            line += ' recursesubdirs createallsubdirs skipifsourcedoesntexist; Excludes: "__pycache__,*.pyc,*.local.json' + (',' + exclude if exclude else '') + '"'
        if rename:
            line += f'; DestName: "{rename}"'
        files.append(line)
    desktop = root / "output/desktop"
    exe = key + ".exe"
    icon = root / ("desktop-windows/agent.ico" if roost else "static/classroom.ico")
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    sources = ["Desktop.cs","TerminalPanel.cs"] if roost else ["Classroom.cs"]
    dlls = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
    subprocess.run([csc, "/nologo","/target:winexe","/platform:x64","/codepage:65001",f"/out:{tmp/exe}",
                    f"/win32icon:{icon}", *[f"/r:{desktop/dll}" for dll in dlls],
                    *[root/"desktop-windows"/s for s in sources]], check=True)
    add(tmp / exe)
    for f in [*dlls,"WebView2Loader.dll","WebView2-LICENSE.txt"]:
        add(desktop/f)
    for f in ["app","static","scripts","deploy","run.py","desktop_launcher.py"]:
        add(root/f, f if (root/f).is_dir() else "")
    if roost:
        add(root/"desktop-windows/terminal","terminal")
        add(root/"desktop-windows/terminal","desktop-windows/terminal")
        add(root/"desktop-windows/terminal_host.py")
        add(root/"desktop-windows/terminal_host.py","desktop-windows")
        add(root/"container","container")
    base = Path(sys.base_prefix)
    for f in ["python.exe","pythonw.exe","python3.dll","python312.dll","vcruntime140.dll","vcruntime140_1.dll","LICENSE.txt","DLLs","Lib","tcl"]:
        add(base/f,"runtime/"+f if (base/f).is_dir() else "runtime",exclude="site-packages,test,tests" if f=="Lib" else "")
    add(Path(sys.prefix)/"Lib/site-packages","runtime/Lib/site-packages")
    if (root/".agent-libs-85fb963").exists():
        add(root/".agent-libs-85fb963",".agent-libs-85fb963",exclude="*.whl")
    add(opts.node,"tools",rename="node.exe")
    modules = tmp/"pi/node_modules"
    copy_pi(opts.pi, modules)
    add(tmp/"pi","tools/pi")
    iss = tmp/"build.iss"
    iss.write_text(f"""[Setup]
AppId={key}.Standalone
AppName={name}
AppVersion=2.0.0
DefaultDirName={{localappdata}}\\Programs\\{key}Desktop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir={out}
OutputBaseFilename={key}-Standalone-Setup
SetupIconFile={icon}
UninstallDisplayIcon={{app}}\\{exe}
Compression=zip/3
SolidCompression=no
[Icons]
Name: "{{userprograms}}\\{name}"; Filename: "{{app}}\\{exe}"
Name: "{{userdesktop}}\\{name}"; Filename: "{{app}}\\{exe}"
[Files]
"""+"\n".join(files),encoding="utf-8-sig")
    subprocess.run([opts.iscc,"/Q",iss],check=True)
