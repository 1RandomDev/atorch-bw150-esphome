#!/usr/bin/env python3
"""Apply the patches of this directory to a firmware and build a file that can be flashed.

The firmware can be a complete flash dump, a firmware file or an unpacked file.
A patch is only applied if the original bytes are exactly the expected ones, so
a patch for another firmware version is refused. See README.md for the format.
"""
import argparse
import re
import sys
from pathlib import Path

from jieli_image import AREA, Image, ImageError, pack

PATCH_DIR = Path(__file__).resolve().parent / "patches"
CPU_BASE = 0x1E00000  # CPU address of the app area
CHIP_KEY = 0x8D07


class PatchError(Exception):
    pass


class Hunk:
    def __init__(self, address):
        self.address = address
        self.old = b""
        self.new = b""


def read_patch(path):
    """Return the hunks of a patch file."""
    hunks = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        if match := re.match(r"@ (?:0x)?([0-9A-Fa-f]{8})\b", line):
            hunks.append(Hunk(int(match[1], 16)))
        elif hunks and (match := re.match(r"([-+ ]) ((?:[0-9A-Fa-f]{2})+)(?:\s|$)", line)):
            data = bytes.fromhex(match[2])
            if match[1] != "+":
                hunks[-1].old += data
            if match[1] != "-":
                hunks[-1].new += data
        else:
            raise PatchError(f"{path.name}, line {number}: not understood: {line}")
    for hunk in hunks:
        if len(hunk.old) != len(hunk.new):
            raise PatchError(f"{path.name}, 0x{hunk.address:08X}: {len(hunk.old)} old but {len(hunk.new)} new bytes")
    if not hunks:
        raise PatchError(f"{path.name}: no changes found")
    return hunks


def apply_patch(firmware, name, hunks):
    for hunk in hunks:
        start = hunk.address - CPU_BASE + AREA
        end = start + len(hunk.old)
        if start < AREA or end > len(firmware):
            raise PatchError(f"{name}: address 0x{hunk.address:08X} is outside of the firmware")
        found = bytes(firmware[start:end])
        if found != hunk.old:
            reason = "already applied" if found == hunk.new else "made for another firmware or in conflict with another patch"
            raise PatchError(f"{name}: unexpected bytes at 0x{hunk.address:08X}, the patch is {reason}")
        firmware[start:end] = hunk.new


def load(path):
    """Return the unpacked firmware of any supported file."""
    data = path.read_bytes()
    if data[AREA + 16:AREA + 29] == b"app_area_head":
        return bytearray(data), CHIP_KEY
    image = Image(data)
    return bytearray(image.data[:AREA] + image.area), image.key


def main():
    available = {path.stem: path for path in sorted(PATCH_DIR.glob("*.patch"))}
    parser = argparse.ArgumentParser(
        description="Apply patches to a firmware and build a file that can be flashed.",
        epilog="available patches: " + (", ".join(available) or "none"))
    parser.add_argument("firmware", type=Path, help="original firmware: flash dump, firmware file or unpacked file")
    parser.add_argument("output", type=Path, help="patched firmware file, ready to be installed")
    parser.add_argument("patches", nargs="*", metavar="patch", help="names of the patches (default: all)")
    parser.add_argument("-f", "--force", action="store_true", help="overwrite the output file")
    args = parser.parse_args()

    try:
        names = [name.removesuffix(".patch") for name in args.patches] or list(available)
        if unknown := [name for name in names if name not in available]:
            raise PatchError(f"unknown patch: {', '.join(unknown)}")
        if args.output.exists() and args.output.samefile(args.firmware):
            raise PatchError("the output would overwrite the original firmware")
        firmware, key = load(args.firmware)
        for name in dict.fromkeys(names):
            hunks = read_patch(available[name])
            apply_patch(firmware, name, hunks)
            print(f"Applied {name}: {len(hunks)} places")
        image = pack(bytes(firmware), key)
        with open(args.output, "wb" if args.force else "xb") as f:
            f.write(image.data)
        print(f"{image.describe()}, all checksums are correct")
        print(f"Saved {args.output}")
    except FileExistsError:
        sys.exit(f"Error: {args.output} already exists, use --force to overwrite it")
    except (PatchError, ImageError, OSError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
