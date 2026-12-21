#!/usr/bin/env python3
"""Build a self-contained song2daw for Linux or Windows, from the repository root:

    python3 packaging/portable/build.py linux-x86_64     # or linux-aarch64, on a machine of that arch
    python packaging/portable/build.py windows-x64       # on Windows

Output in dist/:
    song2daw-<ver>-linux-<arch>.tar.gz    unpack anywhere and run ./install.sh (no root needed)
    song2daw-<ver>-linux-<arch>.deb       Debian/Ubuntu: installs to /opt/song2daw, `song2daw` on PATH
    song2daw-<ver>-windows-x64.zip        portable folder (the setup .exe is built from the same folder
                                          by packaging/windows/song2daw.iss)

The folder holds everything, so the tool works offline once installed:
    python/       standalone CPython 3.11 with song2daw, Basic Pitch, Demucs, PyTorch (CPU), ffmpeg
    models/       the Demucs htdemucs_6s weights
    instruments/  the starter set of sampled instruments (song2daw instruments starter)
    soundcraft/   the WaveCraft release for this platform (SoundCraft with multi-sampled instruments)
    bin/          song2daw, soundcraft, soundcraft-cli launchers (put this folder on PATH)

Nothing in it records its own location, so it can be moved. Needs uv and gh (to fetch the SoundCraft
release; set GH_TOKEN). SOUNDCRAFT_REPO picks where SoundCraft comes from (default SeeingSites/WaveCraft,
SoundCraft with multi-sampled instruments) and SOUNDCRAFT_TAG a release (default: the latest).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGETS = {
    # target: (SoundCraft asset pattern, Debian architecture)
    "linux-x86_64": ("soundcraft-*-linux-x86_64.tar.gz", "amd64"),
    "linux-aarch64": ("soundcraft-*-linux-aarch64.tar.gz", "arm64"),
    "windows-x64": ("soundcraft-*-windows-x64-portable.zip", None),
}
VC_RUNTIME = ["vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll"]


def run(*cmd, **kw) -> subprocess.CompletedProcess:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def version() -> str:
    m = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    assert m, "no version in pyproject.toml"
    return m.group(1)


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else ""
    if target not in TARGETS:
        sys.exit(f"usage: build.py {{{','.join(TARGETS)}}}")
    pattern, deb_arch = TARGETS[target]
    windows = target.startswith("windows")
    ver = version()
    name = f"song2daw-{ver}-{target}"
    work = ROOT / "build" / "portable" / target
    stage = work / name
    dist = ROOT / "dist"
    shutil.rmtree(work, ignore_errors=True)
    stage.mkdir(parents=True)
    dist.mkdir(exist_ok=True)
    env = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(work / "pyinst"), UV_CACHE_DIR=str(work / "uv-cache"))

    print("== Python 3.11 (standalone, relocatable)", flush=True)
    run("uv", "python", "install", "3.11", env=env)
    found = [d for d in (work / "pyinst").iterdir()
             if d.is_dir() and not d.is_symlink() and d.name.startswith("cpython-3.11.")]
    assert len(found) == 1, found
    shutil.copytree(found[0], stage / "python", symlinks=True)
    py = stage / "python" / ("python.exe" if windows else "bin/python3")
    # numba/llvmlite only as prebuilt wheels (uv then picks the newest version that has one), and PyTorch
    # from its CPU-only index: PyPI's Linux PyTorch carries several GB of CUDA libraries.
    pip = ["uv", "pip", "install", "--python", py, "--break-system-packages",
           "--only-binary", "llvmlite", "--only-binary", "numba", "--torch-backend", "cpu"]
    # Some dependencies build C code with CMake; CMake 4 refuses their old minimum-version lines.
    env["CMAKE_POLICY_VERSION_MINIMUM"] = "3.5"
    run(*pip, f"{ROOT}[all]", env=env)
    listed = run(*pip[:2], "list", "--python", py, capture_output=True, text=True, env=env).stdout
    assert "nvidia" not in listed.lower(), "CUDA packages slipped in:\n" + listed

    print("== Demucs weights (htdemucs_6s)", flush=True)
    models = stage / "models"
    run(py, "-c", "from demucs.pretrained import get_model; get_model('htdemucs_6s')",
        env=dict(env, TORCH_HOME=str(models), HF_HOME=str(models / "hf")))
    if not any(f.is_file() and f.stat().st_size > 10_000_000 for f in models.rglob("*")):
        sys.exit(f"Demucs weights did not land in {models}")

    print("== starter instruments (sampled, thinned)", flush=True)
    run(py, "-m", "song2daw", "instruments", "starter", str(stage / "instruments"), env=env)

    repo = os.environ.get("SOUNDCRAFT_REPO", "SeeingSites/WaveCraft")
    print(f"== SoundCraft ({repo} release)", flush=True)
    tag = os.environ.get("SOUNDCRAFT_TAG") or run(
        "gh", "release", "view", "-R", repo, "--json", "tagName", "-q", ".tagName",
        capture_output=True, text=True).stdout.strip()
    dl = work / "dl"
    run("gh", "release", "download", tag, "-R", repo, "-p", pattern, "-D", dl)
    archive = next(dl.iterdir())
    unpacked = work / "sc"
    if windows:
        zipfile.ZipFile(archive).extractall(unpacked)
        exe = next(unpacked.rglob("soundcraft-cli.exe"))
        shutil.copytree(exe.parent, stage / "soundcraft")
        # The portable SoundCraft (and PyTorch) need the Visual C++ runtime: ship it app-local
        # (Microsoft allows this), so nothing has to be installed system-wide.
        system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        for dll in VC_RUNTIME:
            for dest in (stage / "soundcraft", stage / "python"):
                if (system32 / dll).is_file() and not (dest / dll).exists():
                    shutil.copy2(system32 / dll, dest / dll)
    else:
        with tarfile.open(archive) as t:
            t.extractall(unpacked, filter="tar")
        cli = next(unpacked.rglob("bin/soundcraft-cli"))
        shutil.copytree(cli.parent.parent, stage / "soundcraft", symlinks=True)
    (stage / "SOUNDCRAFT_VERSION").write_text(archive.name + "\n")

    print("== launchers", flush=True)
    bin_dir = stage / "bin"
    bin_dir.mkdir()
    if windows:
        (bin_dir / "song2daw.cmd").write_text(
            "@echo off\r\n"
            "rem song2daw launcher: the bundled Python, models (offline) and soundcraft-cli.\r\n"
            "setlocal\r\n"
            'set "HERE=%~dp0.."\r\n'
            'if not defined SONG2DAW_MODELS set "SONG2DAW_MODELS=%HERE%\\models"\r\n'
            'if not defined TORCH_HOME set "TORCH_HOME=%HERE%\\models"\r\n'
            'if not defined HF_HOME set "HF_HOME=%HERE%\\models\\hf"\r\n'
            'if not defined SONG2DAW_STARTER set "SONG2DAW_STARTER=%HERE%\\instruments"\r\n'
            'if not defined SOUNDCRAFT_CLI set "SOUNDCRAFT_CLI=%HERE%\\soundcraft\\soundcraft-cli.exe"\r\n'
            'set "PYTHONUTF8=1"\r\n'
            '"%HERE%\\python\\python.exe" -m song2daw.cli %*\r\n'
            "exit /b %ERRORLEVEL%\r\n")
        (bin_dir / "soundcraft-cli.cmd").write_text(
            '@"%~dp0..\\soundcraft\\soundcraft-cli.exe" %*\r\n@exit /b %ERRORLEVEL%\r\n')
        (bin_dir / "soundcraft.cmd").write_text('@start "" "%~dp0..\\soundcraft\\soundcraft.exe" %*\r\n')
    else:
        launcher = bin_dir / "song2daw"
        launcher.write_text(
            "#!/bin/sh\n"
            "# song2daw launcher: the bundled Python, models (offline) and soundcraft-cli.\n"
            'HERE="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"\n'
            'export SONG2DAW_MODELS="$HERE/models"\n'
            'export TORCH_HOME="${TORCH_HOME:-$HERE/models}"\n'
            'export HF_HOME="${HF_HOME:-$HERE/models/hf}"\n'
            'export SONG2DAW_STARTER="${SONG2DAW_STARTER:-$HERE/instruments}"\n'
            'export SOUNDCRAFT_CLI="${SOUNDCRAFT_CLI:-$HERE/soundcraft/bin/soundcraft-cli}"\n'
            'exec "$HERE/python/bin/python3" -m song2daw.cli "$@"\n')
        launcher.chmod(0o755)
        for tool in ("soundcraft", "soundcraft-cli"):
            if (stage / "soundcraft" / "bin" / tool).exists():
                (bin_dir / tool).symlink_to(f"../soundcraft/bin/{tool}")
        for script in ("install.sh", "uninstall.sh"):
            shutil.copy2(ROOT / "packaging" / "portable" / script, stage / script)
            (stage / script).chmod(0o755)
    shutil.copy2(ROOT / "LICENSE", stage / "LICENSE")
    shutil.copy2(ROOT / "docs" / "WALKTHROUGH.md", stage / "WALKTHROUGH.md")
    for cache in list(stage.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)

    print("== smoke test", flush=True)
    launcher = bin_dir / ("song2daw.cmd" if windows else "song2daw")
    run(*(["cmd", "/c", launcher] if windows else [launcher]), "doctor")

    print("== archives", flush=True)
    if windows:
        out = Path(shutil.make_archive(str(dist / name), "zip", work, name))
        print(out)
    else:
        out = dist / f"{name}.tar.gz"
        run("tar", "-C", work, "-czf", out, name)
        print(out)
        build_deb(stage, ver, deb_arch, dist / f"{name}.deb", work)
    # For the Windows setup .exe (packaging/windows/song2daw.iss) and for CI to find the folder.
    (dist / f"{name}.stage").write_text(str(stage))


def build_deb(stage: Path, ver: str, arch: str, out: Path, work: Path) -> None:
    """Debian package: the same folder at /opt/song2daw, `song2daw` in /usr/bin, a menu entry for the
    bundled SoundCraft. It leaves /usr/bin/soundcraft* alone, so SoundCraft's own .deb can sit beside it."""
    root = work / "deb"
    shutil.rmtree(root, ignore_errors=True)
    opt = root / "opt" / "song2daw"
    opt.parent.mkdir(parents=True)
    shutil.copytree(stage, opt, symlinks=True)
    for script in ("install.sh", "uninstall.sh"):
        (opt / script).unlink(missing_ok=True)
    (root / "usr" / "bin").mkdir(parents=True)
    (root / "usr" / "bin" / "song2daw").symlink_to("/opt/song2daw/bin/song2daw")
    apps = root / "usr" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "song2daw-soundcraft.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=SoundCraft (song2daw)\nComment=Open song2daw sessions\n"
        "Exec=/opt/song2daw/soundcraft/bin/soundcraft %F\nIcon=ai.storyteller.soundcraft\n"
        "Categories=AudioVideo;Audio;Music;\nTerminal=false\n")
    icons = opt / "soundcraft" / "share" / "icons"
    if icons.is_dir():
        shutil.copytree(icons, root / "usr" / "share" / "icons", dirs_exist_ok=True)
    size_kb = sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not f.is_symlink()) // 1024
    (root / "DEBIAN").mkdir()
    (root / "DEBIAN" / "control").write_text(
        f"Package: song2daw\nVersion: {ver}\nArchitecture: {arch}\nMaintainer: SeeingSites\n"
        f"Installed-Size: {size_kb}\nSection: sound\nPriority: optional\n"
        "Depends: libc6 (>= 2.35), libgcc-s1, libasound2 | libasound2t64, libxkbcommon0, libvulkan1 | libegl1\n"
        "Homepage: https://github.com/SeeingSitesInc/suno2daw\n"
        "Description: Turn any song into MIDI and a DAW session you can produce\n"
        " Separates a song into stems (Demucs), transcribes them to MIDI (Basic Pitch) and builds a\n"
        " SoundCraft session, with the tools and models bundled so it works offline.\n")
    run("dpkg-deb", "--root-owner-group", "-Zgzip", "--build", root, out)
    print(out)


if __name__ == "__main__":
    main()
