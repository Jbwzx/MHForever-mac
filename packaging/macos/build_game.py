#!/usr/bin/env python3
"""Makes a game's program from the player's own copy. Part of the Mac release's game kit (scripts/release_macos.py); the
launcher runs it (launcher/native/game_build.cpp) with the Python and compiler of Apple's Command Line Tools.

  build_game.py --disc <disc id> --program <name> --iso <image> --exe <decrypted executable> --out <folder>
                [--progress <file>] [--jobs N]

Python 3.9, standard library only. Nothing is written beside this file: the work goes to a temporary folder next to
--out, which is replaced only once the program is complete.
"""
import argparse
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

KIT = pathlib.Path(__file__).resolve().parent
SRC = KIT / "src"


class Failed(Exception):
    pass


def run(what, command):
    result = subprocess.run([str(c) for c in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        sys.stdout.write(result.stdout.decode("utf-8", "replace"))
        raise Failed(f"{what} failed (code {result.returncode}).")


def main():
    p = argparse.ArgumentParser()
    for name in ("disc", "program", "iso", "exe", "out"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--progress")
    p.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = p.parse_args()

    kit = json.loads((KIT / "kit.json").read_text(encoding="utf-8"))
    if a.disc not in kit["discs"]:
        raise Failed(f"This release cannot make {a.disc}.")

    def progress(done):
        if a.progress:
            pathlib.Path(a.progress + ".new").write_text(f"{done:.3f}\n", encoding="utf-8")
            os.replace(a.progress + ".new", a.progress)

    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    if shutil.disk_usage(out.parent).free < 2 << 30:
        raise Failed("There is not enough free disk space: 2 GB are needed while the game is made.")
    for stale in out.parent.glob("build-*"):  # one that was cut short
        if stale.is_dir() and time.time() - stale.stat().st_mtime > 3600:
            shutil.rmtree(stale, ignore_errors=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=out.parent) as tmp:
        work = pathlib.Path(tmp)
        run("Recompiling the game", [sys.executable, "-I", "-B", SRC / "games/mhfu/tools/prepare.py", "--iso", a.iso,
                                     "--exe", a.exe, "--tools", KIT / "bin", "--region", a.disc, "--work", work])
        progress(0.1)
        generated = work / "generated" / a.disc
        objects = work / "objects"
        objects.mkdir()

        def flags(group):
            return [*kit["flags"], *group["flags"], "-I", generated,
                    *(x for folder in group["includes"] for x in ("-I", SRC / folder))]

        # The headers every file starts with, read once.
        jobs = []
        for name in ("game", "host"):
            group = kit[name]
            header = work / f"{name}.hxx"
            header.write_text("".join(f"#include <{h}>\n" for h in group["precompiled"]), encoding="utf-8")
            run("Compiling", ["/usr/bin/clang++", *flags(group), "-x", "c++-header", header, "-o", f"{header}.pch"])
            files = sorted(generated.glob("*.cpp")) if name == "game" else [SRC / s for s in group["sources"]]
            for file in files:
                jobs.append((file.stat().st_size, ["/usr/bin/clang++", *flags(group), "-include-pch", f"{header}.pch",
                                                   "-c", file, "-o", objects / f"{name}-{file.stem}.o"]))
        jobs.sort(key=lambda job: -job[0])  # the largest first, so that none is left alone at the end
        total, done = sum(size for size, _ in jobs), 0
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            running = {pool.submit(run, "Compiling", command): size for size, command in jobs}
            try:
                for job in concurrent.futures.as_completed(running):
                    job.result()
                    done += running[job]
                    progress(0.1 + 0.85 * done / total)
            except BaseException:
                for job in running:
                    job.cancel()
                raise

        made = work / "program"
        made.mkdir()
        listing = work / "objects.txt"
        listing.write_text("".join(f"{f}\n" for f in sorted(objects.iterdir())), encoding="utf-8")
        run("Linking", ["/usr/bin/clang++", *kit["link_flags"], "-filelist", listing,
                        *(KIT / "lib" / x for x in kit["libraries"]), *kit["frameworks"], "-o", made / a.program])
        shutil.copytree(KIT / "fonts", made / "fonts")
        (made / "kit").write_text(kit["id"] + "\n", encoding="utf-8")
        old = work / "old"
        if out.exists():
            os.rename(out, old)
        os.rename(made, out)
    progress(1)
    print(f"{a.program}: {len(jobs)} files in {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    try:
        main()
    except Failed as error:
        sys.exit(str(error))
