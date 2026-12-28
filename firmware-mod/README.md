# Modified firmware

Patches for the original firmware V1.1.0 of the BW150, which also runs on the new variant of the DL24. Every change is a small text file in [patches](patches) with the address, the old and new machine code and the reason. The firmware itself is not needed to read or review them.

| Patch | Firmware | Change | Status |
| ----- | -------- | ------ | ------ |
| [bluetooth-off](patches/bluetooth-off.patch) | BW150 1.1.0 | Bluetooth is never started. | Tested in an emulator, not confirmed on a device yet |
| [fan-idle-off](patches/fan-idle-off.patch) | BW150 1.1.0 | The fan is off while the load is off and the temperature is below 50°C. Without it, the fan runs at 20% whenever the device is not in standby. | Tested in an emulator, not confirmed on a device yet |

The patches do not change the Tuya data points, so ESPHome works the same with the original and the modified firmware.

## Prebuilt files

| File | Patches |
| ---- | ------- |
| [BW150-6321-APP-1-1-0-UPP-fanfix.bin](BW150-6321-APP-1-1-0-UPP-fanfix.bin) | fan-idle-off |
| [BW150-6321-APP-1-1-0-UPP-fanfix-nobluetooth.bin](BW150-6321-APP-1-1-0-UPP-fanfix-nobluetooth.bin) | fan-idle-off, bluetooth-off |

Install them over USB with the BW150 desktop app, in the same way as the official firmware. To go back, install the official file again. This is an unofficial modification, use it at your own risk.

## Building it yourself
Download the official firmware from [Atorch](http://en.atorch.cn/NewsDetail.aspx?ID=84) and run the commands in this directory. Only Python 3.9 or newer is needed.
```sh
# Apply all patches
python3 apply_patches.py BW150-6321-APP-1-1-0-UPP.bin firmware_patched.bin

# or only some of them
python3 apply_patches.py BW150-6321-APP-1-1-0-UPP.bin firmware_patched.bin fan-idle-off
```
The script checks the original bytes before it changes them and refuses a patch that does not fit. It also updates the checksums and encrypts the result. The version number stays the same.

### Using bluetooth-off
There is no setting, Bluetooth is off as long as the patched firmware is installed. The Bluetooth connection to the Atorch app and PC software no longer works. WiFi and USB, including the firmware update over USB, do not use this part of the firmware. To keep Bluetooth, use the firmware without this patch.

## Patch format
```diff
# Comment
@ 01E3DC14 what this place does
  c0ffa0080000  mov r0,#0x8a0
- 4561          lb.u r5,[r0 + 0x14]
+ 0570          mov r5,#0x0
```
- `@` starts a change at a CPU address. File offset `0x4000` of an unpacked file is address `0x1E00000`.
- `-` original bytes, `+` new bytes, a space marks bytes that stay the same. Only the hex digits are used, the text behind them is a comment.
- Old and new code need the same length. Bytes are in the order of the file.

## Finding the right place
1. Decrypt the firmware with `python3 jieli_image.py unpack <firmware>.bin firmware.plain` and cut off the first `0x4000` bytes.
2. Load the rest as raw binary at `0x1E00000` in Ghidra. The AC632N core is `q32s`, the processor module is in [e2control-bt-kindle-page-turner](https://github.com/felipe-dos-santos81/e2control-bt-kindle-page-turner) (`ghidra/JieLi`). The automatic analysis misses a lot of code, disassemble `0x1E002C4`-`0x1E53F00` completely.
3. Start from a text of the menu or from a Tuya data point. The data points are received from about `0x1E07A20` and reported from about `0x1E07450`.

Known variables of firmware 1.1.0, the settings start at `0x8A0`:

| Address | Type | Content |
| ------- | ---- | ------- |
| `0x8B4` | byte | Seconds until standby |
| `0x8DC` | float | "Fan open temperature" (data point 120), not used by the fan control |
| `0x3FEC` | byte | Load is on |
| `0x3FF1`, `0x3FF2` | byte | Limit time, hours and minutes |
| `0x4007`, `0x4008` | byte | Remaining time, minutes and hours |
| `0x419C` | float | Temperature used by the fan control |
