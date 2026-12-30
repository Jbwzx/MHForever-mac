#!/usr/bin/env python3
"""Assemble MHForever.app from a macOS build folder.

  package_macos.py --build <build folder> [--out <dir>] [--sign <identity>]

It takes the launcher, MHForever-cli, the 3DS runtime and every game program that sits beside the launcher in the build
folder (CMake places them there), with their fonts, the icon and the licences. The programs go to Contents/MacOS, where
the launcher looks for them; the fonts to Contents/Resources, with a link beside the programs. It never takes game data:
only the names below are copied.

--sign: a "Developer ID Application" identity. Without it the app is signed ad hoc, which runs on the Mac that built it;
one downloaded from elsewhere also needs notarization to open without a warning.
"""
import argparse
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROGRAMS = ["MHForever", "MHForever-cli"]  # always there
OPTIONAL = re.compile(r"(mhf_3ds_play|(mhfu|mhf1|mhf2|mhp3|mhdos)(-[a-z0-9]+)*)")
MINIMUM_SYSTEM = "13.3"  # CMAKE_OSX_DEPLOYMENT_TARGET in CMakeLists.txt


def run(*command):
    subprocess.run([str(c) for c in command], check=True)


def make_icon(target):
    branding = ROOT / "assets/branding"
    with tempfile.TemporaryDirectory() as tmp:
        iconset = pathlib.Path(tmp) / "MHForever.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            shutil.copyfile(branding / f"icon-{size}.png", iconset / f"icon_{size}x{size}.png")
            if size != 512:
                double = branding / f"icon-{size * 2}.png"
                if double.is_file():
                    shutil.copyfile(double, iconset / f"icon_{size}x{size}@2x.png")
        run("iconutil", "-c", "icns", iconset, "-o", target)


def project_version():
    return re.search(r"project\(MHForever VERSION ([0-9.]+)", (ROOT / "CMakeLists.txt").read_text(encoding="utf-8"))[1]


def package(build, out, sign="-", kit=None):
    """The app; with `kit` (release_macos.py), without the games' programs."""
    source = build / "launcher"
    programs = [source / n for n in PROGRAMS]
    for program in programs:
        if not program.is_file():
            sys.exit("error: " + f"{program} is not there: build the launcher first")
    if kit is None:  # with a kit, no program of a game
        programs += sorted(f for f in source.iterdir() if f.is_file() and OPTIONAL.fullmatch(f.name))
    games = [f.name for f in programs[2:] if f.name != "mhf_3ds_play"]
    if games and not (source / "fonts").is_dir():
        sys.exit("error: " + f"{source / 'fonts'} is not there: the games need it")

    version = project_version()
    app = out / "MHForever.app"
    if app.exists():
        shutil.rmtree(app)
    macos, resources = app / "Contents/MacOS", app / "Contents/Resources"
    macos.mkdir(parents=True)
    resources.mkdir()
    for program in programs:
        shutil.copy2(program, macos / program.name)
        run("strip", "-S", macos / program.name)  # debug information names this machine's folders
    if games:
        shutil.copytree(source / "fonts", resources / "fonts")
        (macos / "fonts").symlink_to("../Resources/fonts")
    if kit is not None:
        shutil.copytree(kit, resources / "gamekit")
        (macos / "gamekit").symlink_to("../Resources/gamekit")
    make_icon(resources / "MHForever.icns")
    licenses = resources / "licenses"
    licenses.mkdir()
    for name in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copyfile(ROOT / name, licenses / name)
    shutil.copytree(ROOT / "third_party/ffmpeg", licenses / "ffmpeg")
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({
            "CFBundleName": "MHForever",
            "CFBundleDisplayName": "MHForever",
            "CFBundleIdentifier": "io.github.jbwzx.mhforever-mac",
            "CFBundleExecutable": "MHForever",
            "CFBundleIconFile": "MHForever",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": MINIMUM_SYSTEM,
            "LSApplicationCategoryType": "public.app-category.games",
            "NSHighResolutionCapable": True,
        }, f)
    options = [] if sign == "-" else ["--options", "runtime", "--timestamp"]
    for tool in sorted((resources / "gamekit/bin").glob("*")):
        run("codesign", "--force", "--sign", sign, *options, tool)
    for program in programs[1:]:
        run("codesign", "--force", "--sign", sign, *options, macos / program.name)
    run("codesign", "--force", "--sign", sign, *options, app)
    run("codesign", "--verify", "--strict", "--deep", app)
    print(f"{app}: MHForever {version}, games: {', '.join(games) or 'none'}")
    return app


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--build", required=True, type=pathlib.Path)
    p.add_argument("--out", type=pathlib.Path, default=ROOT / "build")
    p.add_argument("--sign", default="-")
    a = p.parse_args()

    package(a.build, a.out, a.sign)


if __name__ == "__main__":
    main()
