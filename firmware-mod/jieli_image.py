#!/usr/bin/env python3
"""Check, decrypt and rebuild firmware images of JieLi AC632N based Atorch devices.

  info    check all checksums and show the content
  unpack  cut the firmware out of a flash dump and decrypt it for analysis or changes
  pack    recalculate the checksums and encrypt an unpacked file again

File offset 0x4000 is CPU address 0x1E00000. Changes have to keep the size of
the files inside the image.
"""
import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

AREA = 0x4000  # start of the encrypted app area, everything before is the boot loader
FIRST_ENTRY = 0x20
ENTRY_SIZE = 32


class ImageError(Exception):
    pass


def _crc_table():
    table = []
    for value in range(256):
        crc = value << 8
        for _ in range(8):
            crc = (crc << 1 ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
        table.append(crc)
    return table


CRC_TABLE = _crc_table()


def crc16(data):
    crc = 0
    for byte in data:
        crc = (crc << 8 & 0xFF00) ^ CRC_TABLE[crc >> 8 ^ byte]
    return crc


def key_stream(key, length):
    out = bytearray()
    for _ in range(length):
        out.append(key & 0xFF)
        key = (key << 1 ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF
    return bytes(out)


def xor(data, stream):
    return bytes(a ^ b for a, b in zip(data, stream))


def crypt_area(data, key):
    """Encrypt or decrypt the app area, each 32 byte block has its own key."""
    return b"".join(xor(data[i:i + 32], key_stream(key ^ (i >> 2 & 0xFFFF), 32)) for i in range(0, len(data), 32))


def find_key(block):
    """Find the chip key with the first 32 bytes of the app area."""
    if block[16:29] == b"app_area_head":
        raise ImageError("this is an unpacked file, use the pack command of jieli_image.py first")
    for key in range(0x10000):
        plain = xor(block, key_stream(key, 32))
        if plain[16:29] == b"app_area_head" and crc16(plain[2:]) == struct.unpack_from("<H", plain)[0]:
            return key
    raise ImageError("no app area found, this is not a firmware image or the flash is damaged")


def boot_header_valid(data):
    return all(Entry(xor(data[i:i + ENTRY_SIZE], key_stream(0xFFFF, ENTRY_SIZE))).valid for i in range(0, 0xA0, ENTRY_SIZE))


class Entry:
    def __init__(self, raw):
        self.header_crc, self.data_crc, self.offset, self.size = struct.unpack_from("<HHII", raw)
        self.name = re.split(rb"[\0\xff]", raw[16:])[0].decode("ascii", "replace")
        self.valid = crc16(raw[2:]) == self.header_crc


def area_entries(area):
    """Yield (position, entry) of the directory, which ends where the first file begins."""
    end = FIRST_ENTRY + ENTRY_SIZE
    position = FIRST_ENTRY
    while position < end:
        entry = Entry(area[position:position + ENTRY_SIZE])
        if position == FIRST_ENTRY:
            if not entry.valid or entry.offset > 0x1000:
                raise ImageError("the directory of the app area is damaged")
            end = entry.offset
        if entry.valid:
            yield position, entry
        position += ENTRY_SIZE


class Image:
    """Firmware image. The plain app area is in self.area, the encrypted image in self.data."""

    def __init__(self, data, key=None):
        if len(data) < AREA + 0x1000:
            raise ImageError("the file is too small")
        self.key = find_key(data[AREA:AREA + 32]) if key is None else key
        head = crypt_area(data[AREA:AREA + 0x1000], self.key)
        reserved = {entry.name: entry for _, entry in area_entries(head)}
        if "PRCT" not in reserved:
            raise ImageError("the length of the firmware is unknown")
        # The PRCT entry covers the boot loader and the app area, settings are stored behind it
        self.length = reserved["PRCT"].size
        settings = min((e.offset for n, e in reserved.items() if n in ("VM", "BTIF", "USERIF")), default=0)
        if self.length % 0x1000 or not AREA < self.length <= settings:
            raise ImageError(f"unexpected firmware length 0x{self.length:X}")
        if len(data) < self.length:
            raise ImageError(f"the file is incomplete, 0x{self.length:X} bytes expected")
        self.data = bytes(data[:self.length])
        self.area = crypt_area(self.data[AREA:], self.key)
        self.check()

    def check(self):
        if not boot_header_valid(self.data):
            raise ImageError("wrong checksum in the boot header")
        head = Entry(self.area[:ENTRY_SIZE])
        self.area_end = struct.unpack_from("<I", self.area, 8)[0]
        if not head.valid or self.area_end > len(self.area):
            raise ImageError("wrong checksum in the header of the app area")
        if crc16(self.area[FIRST_ENTRY:self.area_end]) != head.data_crc:
            raise ImageError("wrong checksum of the app area")
        self.files = [e for _, e in area_entries(self.area) if e.offset + e.size <= self.area_end]
        for entry in self.files:
            if crc16(self.area[entry.offset:entry.offset + entry.size]) != entry.data_crc:
                raise ImageError(f"wrong checksum of {entry.name}")

    @property
    def model(self):
        match = re.search("ATORCH [ -~]{3,40}?V[0-9.]{5,}".encode(), self.area.replace(b"\0", b""))
        return match[0].decode() if match else "unknown"

    def describe(self):
        return f"{self.model}, 0x{self.length:X} bytes, chip key 0x{self.key:04X}"


def update_checksums(area):
    """Recalculate all checksums of a plain app area in place, inner ones first."""
    end = struct.unpack_from("<I", area, 8)[0]
    for position, entry in list(area_entries(area)):
        if entry.offset + entry.size <= end:
            struct.pack_into("<H", area, position + 2, crc16(area[entry.offset:entry.offset + entry.size]))
            struct.pack_into("<H", area, position, crc16(area[position + 2:position + ENTRY_SIZE]))
    struct.pack_into("<H", area, 2, crc16(area[FIRST_ENTRY:end]))
    struct.pack_into("<H", area, 0, crc16(area[2:ENTRY_SIZE]))


def pack(plain, key):
    if plain[AREA + 16:AREA + 29] != b"app_area_head":
        raise ImageError("this is not an unpacked image")
    area = bytearray(plain[AREA:])
    update_checksums(area)
    image = Image(plain[:AREA] + crypt_area(area, key), key)
    if image.length != len(plain):
        raise ImageError(f"the file has 0x{len(plain):X} bytes instead of 0x{image.length:X}")
    return image


def number(text):
    return int(text, 0)


def main():
    parser = argparse.ArgumentParser(description="Check, decrypt and rebuild JieLi AC632N firmware images.")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("info", help="check a dump or image and show its content")
    sub.add_argument("input", type=Path)
    sub = commands.add_parser("unpack", help="cut the firmware out of a dump or image and decrypt it")
    sub.add_argument("input", type=Path)
    sub.add_argument("output", type=Path)
    sub = commands.add_parser("pack", help="update the checksums of an unpacked file and encrypt it")
    sub.add_argument("input", type=Path)
    sub.add_argument("output", type=Path)
    sub.add_argument("--key", type=number, default=0x8D07, help="chip key (default: 0x8D07, used by Atorch)")
    args = parser.parse_args()

    try:
        data = args.input.read_bytes()
        if args.command == "pack":
            image = pack(data, args.key)
            result = image.data
        else:
            image = Image(data)
            result = image.data[:AREA] + image.area
        print(f"{image.describe()}, all checksums are correct")
        if args.command == "info":
            for entry in image.files:
                print(f"  {entry.name:16} file offset 0x{AREA + entry.offset:06X}, 0x{entry.size:X} bytes")
            print(f"  SHA-256 of the image: {hashlib.sha256(image.data).hexdigest()}")
            return
        with open(args.output, "xb") as f:  # never overwrites a file
            f.write(result)
        print(f"Saved {args.output}")
    except (ImageError, OSError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
