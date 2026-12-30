#!/usr/bin/env python3
"""The Mac release: MHForever-<version>-macos-arm64.dmg, without any game's code or data.

  release_macos.py [--build build/macos-release] [--out build/release] [--sign <identity>]

The games' programs are recompiled game code, so this release does not carry them. It carries a "game kit" instead
(Contents/Resources/gamekit): our runtime's compiled libraries, the open source files and headers that go with a game's
code, the recompiler, and packaging/macos/build_game.py, which makes the program on the player's Mac from their copy.

The build folder never sees recompiled code either: the game is configured with an empty stand-in for it, which gives
the exact commands and libraries of the real one.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys

import package_macos

ROOT = pathlib.Path(__file__).resolve().parent.parent
DISCS = ["ULES01213"]  # tried on a Mac
TOOLS = ["mhf_recomp", "mhfu_extract_overlays"]


def run(*command, **options):
    return subprocess.run([str(c) for c in command], check=True, **options)


def output(*command):
    return run(*command, stdout=subprocess.PIPE).stdout.decode()


def write_if_changed(path, text):
    if not path.is_file() or path.read_text() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def write_stand_in(folder):
    """The generated folder of a game with no code: the names the host reads, none of them found."""
    names = set()
    for symbols in (ROOT / "games/mhfu/regions").glob("*/symbols.toml"):
        data = re.search(r"^\[data\]$(.*?)(?=^\[|\Z)", symbols.read_text(encoding="utf-8"), re.M | re.S)
        names.update(re.findall(r"^(\w+)\s*=", data[1], re.M))
    lines = "".join(f"inline constexpr std::optional<std::uint32_t> {n} = std::nullopt;\n" for n in sorted(names))
    write_if_changed(folder / "mhfu_region_data.hpp",
                     "#pragma once\n#include <cstdint>\n#include <optional>\nnamespace mhf::psp::generated::mhfu_region_data {\n"
                     + lines + "}\n")
    write_if_changed(folder / "mhfu_programs.cpp",
                     '#include "mhf/psp/generated.hpp"\nnamespace mhf::psp::generated {\n'
                     "std::span<const Program *const> mhfu_programs();\n"
                     "std::span<const Program *const> mhfu_programs() { return {}; }\n}\n")


def compile_command(commands, source):
    return next(shlex.split(c) for c in commands if f"-c {source}" in c)


def make_kit(build, stand_in, kit, version):
    commands = output("ninja", "-C", build, "-t", "commands", "mhfu").split("\n")[1:]
    places = {(build / "_deps").resolve(): pathlib.Path("_deps"), ROOT: pathlib.Path()}

    def place(path):  # where a file of ours goes under src/, None for the system's and the stand-in's
        path = pathlib.Path(os.path.normpath(build / path))
        if path.is_relative_to(stand_in):
            return None
        for base, target in places.items():
            if path.is_relative_to(base) and (base != ROOT or not path.is_relative_to(build)):
                return target / path.relative_to(base)
        return None

    def group(source, own_flags):
        words = compile_command(commands, source)
        includes, flags, i = [], [], 1
        while i < len(words):
            w = words[i]
            if w in ("-Xclang", "-isystem", "-MT", "-MF", "-o", "-c"):
                if w == "-isystem":
                    includes.append(place(words[i + 1]))
                i += 2
                continue
            if w.startswith("-I"):
                includes.append(place(w[2:]))
            elif w.startswith("-D"):
                if w != "-DNDEBUG":
                    flags.append(w)
            elif w in own_flags:
                flags.append(w)
            i += 1
        return {"includes": [str(x) for x in includes if x is not None], "flags": flags}

    main = ROOT / "games/mhfu/host/main.cpp"
    words = compile_command(commands, main)
    common = [w for w in words if re.match(r"-(std|ffp|fno)", w)] + ["-DNDEBUG", "-arch", "arm64", "-w"]
    common += [w for w in words if w.startswith("-mmacosx-version-min")]
    host = group(main, ())
    host["flags"] += ["-O2"]
    game = group(stand_in / "mhfu_programs.cpp", ())
    game["flags"] += ["-O1"]
    game["precompiled"] = ["mhf/psp/generated.hpp", "mhf/psp/resume.hpp"]
    pch = (build / "games/mhfu/CMakeFiles/mhfu.dir/cmake_pch.hxx").read_text()
    host["precompiled"] = re.findall(r"#include <([^>]+)>", pch)
    sources = [w for c in commands if "/mhfu.dir/" in c and " -c " in c and "cmake_pch" not in c.split(" -c ")[1]
               for w in [shlex.split(c)[-1]]]
    host["sources"] = [str(place(s)) for s in sources]

    # Every header those files read.
    copied = set()
    for line in output("ninja", "-C", build, "-t", "deps").split("\n"):
        if line and not line.startswith(" "):
            ours = "/mhfu.dir/" in line or "/mhfu_generated.dir/" in line
        elif line and ours and (target := place(line.strip())) is not None:
            copied.add((pathlib.Path(os.path.normpath(build / line.strip())), target))
    copied.update((pathlib.Path(s), place(s)) for s in sources)
    for name in ("games/mhfu/tools/prepare.py", "games/mhfu/tools/poison_map.py"):
        copied.add((ROOT / name, pathlib.Path(name)))
    for f in (ROOT / "games/mhfu/regions").glob("*/*.toml"):
        copied.add((f, f.relative_to(ROOT)))
    for source, target in sorted(copied):
        (kit / "src" / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, kit / "src" / target)

    link = shlex.split(next(c for c in reversed(commands) if " -o games/mhfu/mhfu " in c))
    link = link[link.index("games/mhfu/mhfu") + 1:]
    link = link[:link.index("&&")]
    (kit / "lib").mkdir()
    libraries, frameworks = [], []
    for w in link:
        if not w.endswith(".a"):
            frameworks.append(w)
        elif not w.endswith("libmhfu_generated.a"):
            name = pathlib.Path(w).name
            if name not in libraries:
                shutil.copyfile(build / w, kit / "lib" / name)
                run("strip", "-S", kit / "lib" / name, stderr=subprocess.DEVNULL)
            libraries.append(name)
    (kit / "bin").mkdir()
    for name in TOOLS:
        found = next(build / d / name for d in ("games/mhfu", "platforms/psp") if (build / d / name).is_file())
        shutil.copy2(found, kit / "bin" / name)
        run("strip", "-S", kit / "bin" / name)
    shutil.copytree(build / "launcher/fonts", kit / "fonts")
    shutil.copyfile(ROOT / "packaging/macos/build_game.py", kit / "build_game.py")

    description = {"discs": DISCS, "flags": common, "game": game, "host": host, "libraries": libraries,
                   "frameworks": frameworks,
                   "link_flags": ["-arch", "arm64", *(w for w in common if w.startswith("-mmacosx"))]}
    digest = hashlib.sha256(json.dumps(description, sort_keys=True).encode())
    for f in sorted(x for x in kit.rglob("*") if x.is_file()):
        digest.update(str(f.relative_to(kit)).encode() + b"\0" + f.read_bytes())
    description["id"] = f"{version}-{digest.hexdigest()[:16]}"
    (kit / "kit.json").write_text(json.dumps(description, indent=1) + "\n")
    (kit / "discs").mkdir()
    for disc in DISCS:
        (kit / "discs" / disc).write_text(description["id"] + "\n")


def audit(app):
    """Nothing of a game, and nothing of this machine."""
    problems = []
    home = str(pathlib.Path.home()).encode()
    for f in app.rglob("*"):
        if f.is_symlink() or not f.is_file():
            continue
        name = str(f.relative_to(app))
        data = f.read_bytes()
        if package_macos.OPTIONAL.fullmatch(f.name) or re.search(r"mhfu_(ovl|part|table)", f.name):
            problems.append(f"{name}: a game's program or recompiled code")
        if f.suffix.lower() in (".iso", ".cso", ".elf", ".prx", ".ovl", ".bin", ".pch", ".pyc"):
            problems.append(f"{name}: not a file of ours")
        if b"Generated by mhf_recomp. Do not edit" in data and f.name != "mhf_recomp":
            problems.append(f"{name}: recompiled code")
        if home in data:
            problems.append(f"{name}: has a path of this machine")
        if re.search(rb"mhfu_(ovl_\w+|part\d+)", data) and f.suffix in (".a", ""):
            problems.append(f"{name}: has the names of recompiled code")
    if problems:
        sys.exit("error: not fit to publish\n  " + "\n  ".join(problems))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--build", type=pathlib.Path, default=ROOT / "build/macos-release")
    p.add_argument("--out", type=pathlib.Path, default=ROOT / "build/release")
    p.add_argument("--sign", default="-")
    a = p.parse_args()
    build, out = a.build.resolve(), a.out.resolve()

    stand_in = build / "stand-in"
    write_stand_in(stand_in)
    maps = f"-ffile-prefix-map={build}/_deps=_deps -ffile-prefix-map={build}=build -ffile-prefix-map={ROOT}=."
    run("cmake", "-S", ROOT, "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_OSX_ARCHITECTURES=arm64",
        "-DMHF_BUILD_TESTS=OFF", "-DMHF_GAMES=mhfu", f"-DMHF_MHFU_GENERATED={stand_in}", f"-DCMAKE_C_FLAGS={maps}",
        f"-DCMAKE_CXX_FLAGS={maps}", f"-DCMAKE_OBJCXX_FLAGS={maps}", f"-DCMAKE_OBJC_FLAGS={maps}")
    run("cmake", "--build", build)

    version = package_macos.project_version()
    kit = build / "gamekit"
    shutil.rmtree(kit, ignore_errors=True)
    kit.mkdir()
    make_kit(build, stand_in, kit, version)
    shutil.rmtree(out, ignore_errors=True)
    disk = out / "disk"
    disk.mkdir(parents=True)
    app = package_macos.package(build, disk, a.sign, kit)
    audit(app)

    (disk / "Applications").symlink_to("/Applications")
    shutil.copyfile(ROOT / "packaging/macos/README.txt", disk / "Read me first.txt")
    dmg = out / f"MHForever-{version}-macos-arm64.dmg"
    run("hdiutil", "create", "-quiet", "-volname", "MHForever", "-srcfolder", disk, "-fs", "HFS+", "-format", "UDZO", dmg)
    digest = hashlib.sha256(dmg.read_bytes()).hexdigest()
    (out / "SHA256SUMS").write_text(f"{digest}  {dmg.name}\n")
    print(f"{dmg}: {dmg.stat().st_size / 1e6:.0f} MB, sha256 {digest}")


if __name__ == "__main__":
    main()
