#!/usr/bin/env python3
"""Patch the Atorch BW150 V1.1.0 firmware so the fan stays off while idle.

The stock BW150 firmware keeps the fan at 20 % duty for as long as the
"Enter Standby Time" countdown (RAM 0x8B4, seconds) is running. The DL24
firmware does not have this condition. This script removes it:

    0x01E3DC1A:  lb.u r5,[r0 + 0x14]   ->   mov r5,#0x0

Everything else is unchanged: fan on while the load is running, temperature
controlled speed, full speed above 80 C / 9.95 A / 99.5 W, and cool-down while
the temperature is 50 C or higher.

Usage: patch_bw150_fan.py BW150-6321-APP-1-1-0-UPP.bin output.bin
"""
import argparse
import hashlib
import struct
import sys

EXPECTED_SHA256 = "009e6b5c344c26e8d4949293248241fa65d9d053f4577ef17e38569fe8ae99ad"
CHIP_KEY = 0x8D07
AREA = 0x4000           # file offset of the encrypted app area
XIP_BASE = 0x1E00000    # CPU address of the app area
APP_ENTRY = 0x20        # directory entry of app.bin inside the app area

PATCHES = [
    # (CPU address, original bytes, patched bytes)
    (0x1E3DC1A, bytes.fromhex("4561"), bytes.fromhex("0570")),
]


def crc16(data):
    """CRC-16, polynomial 0x1021, initial value 0."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def sfc_crypt(data):
    """JieLi SFC cipher (symmetric): one LFSR key stream per 32-byte block."""
    out = bytearray(data)
    for block in range(0, len(out), 32):
        key = CHIP_KEY ^ ((block >> 2) & 0xFFFF)
        for i in range(block, min(block + 32, len(out))):
            out[i] ^= key & 0xFF
            key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF
    return out


def update_crcs(area):
    """Recalculate the app.bin entry and the app area header, inner one first."""
    offset, size = struct.unpack_from("<II", area, APP_ENTRY + 4)
    struct.pack_into("<H", area, APP_ENTRY + 2, crc16(area[offset:offset + size]))
    struct.pack_into("<H", area, APP_ENTRY, crc16(area[APP_ENTRY + 2:APP_ENTRY + 32]))
    end = struct.unpack_from("<I", area, 8)[0]
    struct.pack_into("<H", area, 2, crc16(area[0x20:end]))
    struct.pack_into("<H", area, 0, crc16(area[2:32]))


def main():
    parser = argparse.ArgumentParser(description="Disable the idle fan of the BW150 firmware.")
    parser.add_argument("input", help="original BW150-6321-APP-1-1-0-UPP.bin")
    parser.add_argument("output", help="patched firmware file to create")
    args = parser.parse_args()

    with open(args.input, "rb") as f:
        original = f.read()
    if hashlib.sha256(original).hexdigest() != EXPECTED_SHA256:
        sys.exit("Error: input is not the known BW150 V1.1.0 firmware, refusing to patch.")

    area = sfc_crypt(original[AREA:])

    # Self-test: rebuilding the unmodified firmware must be byte-identical.
    check = bytearray(area)
    update_crcs(check)
    if original[:AREA] + sfc_crypt(check) != original:
        sys.exit("Error: self-test failed, the image could not be rebuilt identically.")

    for address, old, new in PATCHES:
        pos = address - XIP_BASE
        if area[pos:pos + len(old)] != old:
            sys.exit(f"Error: unexpected bytes at 0x{address:08X}.")
        area[pos:pos + len(new)] = new
        print(f"Patched 0x{address:08X}: {old.hex()} -> {new.hex()}")
    update_crcs(area)

    patched = original[:AREA] + bytes(sfc_crypt(area))
    with open(args.output, "xb") as f:
        f.write(patched)
    changed = [i for i in range(len(original)) if original[i] != patched[i]]
    print(f"Changed file offsets: {', '.join(hex(i) for i in changed)}")
    print(f"Wrote {args.output} ({len(patched)} bytes)")
    print(f"SHA-256: {hashlib.sha256(patched).hexdigest()}")


if __name__ == "__main__":
    main()
