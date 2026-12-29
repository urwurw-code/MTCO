"""Synthetic, self-contained SPD dumps for decoder tests.

These are test fixtures only.  They intentionally do not represent any real
module and are never shown as detected hardware in the application.
"""

from __future__ import annotations

from mtco.spd_decoder.common import crc16_xmodem


def _set_u16(data: bytearray, offset: int, value: int) -> None:
    data[offset] = value & 0xFF
    data[offset + 1] = (value >> 8) & 0xFF


def _ascii(data: bytearray, offset: int, length: int, text: str) -> None:
    raw = text.encode("ascii", "replace")[:length].ljust(length, b" ")
    data[offset:offset + length] = raw


def _ddr5_voltage(volts: float) -> int:
    ones = int(volts)
    hundredths = round((volts - ones) * 100)
    return (ones << 5) + hundredths // 5


def make_ddr5_spd() -> bytes:
    b = bytearray(1024)
    b[0], b[1], b[2], b[3] = 0x30, 0x11, 0x12, 0x02
    b[4] = 0x04                 # 16 Gb, monolithic
    b[6] = 0x20                 # x8
    _set_u16(b, 20, 333)        # 6000 MT/s nominal
    _set_u16(b, 22, 1000)
    b[24] = 0xA0                # CL30, CL34
    b[25] = 0x05                # CL36, CL40
    _set_u16(b, 30, 9990)       # tAA -> CL30
    _set_u16(b, 32, 36 * 333)   # tRCD
    _set_u16(b, 34, 36 * 333)   # tRP
    _set_u16(b, 36, 50 * 333)   # tRAS
    _set_u16(b, 38, 86 * 333)   # tRC
    _set_u16(b, 40, 50 * 333)   # tWR
    _set_u16(b, 42, 295)        # tRFC1 ns
    _set_u16(b, 44, 160)        # tRFC2 ns
    _set_u16(b, 46, 130)        # tRFCSB ns
    b[234] = 0x02               # 1 rank (rank-1 = 0); bit1 is not rank, corrected below
    b[234] = 0x00
    b[235] = 0x22               # 2 channels × 32-bit sub-channel
    # Page 4: manufacturing information
    b[512:514] = bytes([0x80, 0x2C])   # Micron
    b[514] = 0x01
    b[515], b[516] = 0x26, 0x12
    b[517:521] = bytes.fromhex("A1B2C3D4")
    _ascii(b, 521, 30, "SYNTH-DDR5-16G")
    b[551] = 0x11
    b[552:554] = bytes([0x80, 0xAD])   # SK Hynix DRAM
    b[554] = 0x41                       # 'A'
    _set_u16(b, 510, crc16_xmodem(bytes(b[:510])))

    # XMP 3.0 header at 0x280, first profile at 0x2C0.
    header = bytearray(64)
    header[0:4] = bytes([0x0C, 0x4A, 0x30, 0x01])
    _ascii(header, 14, 16, "TEST XMP 6000")
    _set_u16(header, 62, crc16_xmodem(bytes(header[:62])))
    b[640:704] = header
    tck = 312  # ps -> ~6400 MT/s (snapped to 6400 by the decoder)
    p = bytearray(64)
    p[0] = _ddr5_voltage(1.80)
    p[1] = _ddr5_voltage(1.35)
    p[2] = _ddr5_voltage(1.35)
    _set_u16(p, 5, tck)
    p[7] = 0x80                # CL34
    p[8] = 0x01                # CL36
    _set_u16(p, 13, 34 * tck)  # tAA -> CL34
    _set_u16(p, 15, 46 * tck)
    _set_u16(p, 17, 46 * tck)
    _set_u16(p, 19, 67 * tck)
    _set_u16(p, 21, 113 * tck)
    _set_u16(p, 23, 96 * tck)
    _set_u16(p, 25, 295)       # tRFC1 ns
    _set_u16(p, 27, 160)
    _set_u16(p, 29, 130)
    _set_u16(p, 31, 8 * tck)   # tRRD_L ps
    _set_u16(p, 40, 16 * tck)  # tCCD_L_WTR -> tWTR_L
    _set_u16(p, 43, 4 * tck)   # tCCD_S_WTR -> tWTR_S
    _set_u16(p, 46, 8 * tck)   # tCCD_L
    _set_u16(p, 49, 12 * tck)  # tRTP
    _set_u16(p, 52, 32 * tck)  # tFAW
    p[60] = 2                  # 2N
    _set_u16(p, 62, crc16_xmodem(bytes(p[:62])))
    b[704:768] = p

    # AMD EXPO header at 0x340 (profile 3 would share this space), profile at 0x34A.
    b[832:836] = b"EXPO"
    b[836] = 0x10
    b[837] = 0x01
    e = bytearray(40)
    e[0] = _ddr5_voltage(1.35)
    e[1] = _ddr5_voltage(1.35)
    e[2] = _ddr5_voltage(1.80)
    _set_u16(e, 4, tck)
    _set_u16(e, 6, 34 * tck)
    _set_u16(e, 8, 46 * tck)
    _set_u16(e, 10, 46 * tck)
    _set_u16(e, 12, 67 * tck)
    _set_u16(e, 14, 113 * tck)
    _set_u16(e, 16, 96 * tck)
    _set_u16(e, 18, 295)
    _set_u16(e, 20, 160)
    _set_u16(e, 22, 130)
    _set_u16(e, 24, 8 * tck)
    _set_u16(e, 26, 8 * tck)
    _set_u16(e, 32, 32 * tck)
    _set_u16(e, 34, 16 * tck)
    _set_u16(e, 36, 4 * tck)
    _set_u16(e, 38, 12 * tck)
    b[842:882] = e
    return bytes(b)


def make_ddr4_spd() -> bytes:
    b = bytearray(512)
    b[0], b[1], b[2], b[3] = 0x23, 0x11, 0x0C, 0x02
    b[4] = 0x45                 # 8 Gb, 4 bank groups × 4 banks
    b[5] = 0x21
    b[6] = 0x00
    b[11] = 0x03                # 1.2 V nominal
    b[12] = (2 - 1) << 3 | 0x01  # 2 ranks, x8
    b[13] = 0x03                # 64-bit primary bus
    b[14] = 0x80                # thermal sensor
    b[17] = 0x00
    b[18], b[19] = 5, 12        # 625 ps / 1500 ps
    b[20] = 0x80                # CL14
    b[21] = 0xA2                # CL16, CL20, CL22
    b[22] = b[23] = 0
    b[24:27] = bytes([0x6E, 0x6E, 0x6E])
    b[27] = 0x11
    b[28] = 0x00
    b[29] = 0x6E
    _set_u16(b, 30, 0x0AF0)     # tRFC1 350 ns
    _set_u16(b, 32, 0x0820)     # tRFC2 260 ns
    _set_u16(b, 34, 0x0500)     # tRFC4 160 ns
    b[36], b[37] = 0x00, 0xF0   # tFAW 30 ns
    b[38], b[39], b[40] = 0x2B, 0x34, 0x28
    b[41], b[42] = 0x00, 0x78   # tWR 15 ns
    b[43], b[44], b[45] = 0x00, 0x14, 0x3C  # tWTR_S 0x014 ticks, tWTR_L 0x03C ticks
    b[117:126] = b"\x00" * 9
    b[320:322] = bytes([0x80, 0xAD])   # module vendor: SK Hynix
    b[322] = 0x01
    b[323], b[324] = 0x25, 0x10
    b[325:329] = bytes.fromhex("DEADBEEF")
    _ascii(b, 329, 20, "SYNTH DDR4 16GB")
    b[349] = 0x12
    b[350:352] = bytes([0x80, 0xCE])   # DRAM: Samsung
    b[352] = 0x42                       # 'B'
    _set_u16(b, 126, crc16_xmodem(bytes(b[:126])))

    # XMP 2.0 header + profile 1 at 0x189.
    b[384:388] = bytes([0x0C, 0x4A, 0x01, 0x20])
    p = 393
    b[p] = 0xA3                 # 1.35 V
    b[p + 3] = 5                # 625 ps
    b[p + 4] = 0x80             # CL14
    b[p + 5] = 0x02             # CL16
    b[p + 8] = 70               # tCL 14 cycles
    b[p + 9] = 70               # tRCD 14
    b[p + 10] = 70              # tRP 14
    b[p + 11] = 0x00            # tRC/tRAS upper nibbles
    b[p + 12] = 0x96            # tRAS 30 cycles (150 MTB ticks)
    b[p + 13] = 0xE6            # tRC 46 cycles (230 MTB ticks)
    _set_u16(b, p + 14, 2800)   # tRFC1 350 ns
    _set_u16(b, p + 16, 2080)   # tRFC2 260 ns
    _set_u16(b, p + 18, 1280)   # tRFC4 160 ns
    b[p + 20], b[p + 21] = 0x00, 0x78  # tFAW 24 cycles
    b[p + 22], b[p + 23] = 0x14, 0x1E  # tRRD_S 4, tRRD_L 6 cycles
    _set_u16(b, 254, crc16_xmodem(bytes(b[128:254])))
    return bytes(b)


def make_ddr3_spd() -> bytes:
    b = bytearray(256)
    b[0], b[1], b[2], b[3] = 0x92, 0x10, 0x0B, 0x02
    b[4] = 0x04                 # 4 Gb
    b[5] = 0x11                 # row/column addressing
    b[6] = 0x00                 # 1.5 V
    b[7] = 0x08                 # 1 rank, x8
    b[8] = 0x03                 # 64-bit
    b[9] = 0x11                 # FTB = 1/1 = 1 ps
    b[10], b[11] = 1, 8         # MTB = 0.125 ns
    b[12] = 10                  # 1.25 ns -> 1600 MT/s
    b[14] = 0xE0                # CL9, CL10, CL11
    b[15] = 0
    b[16] = 0x6E                # tAA 13.75 ns -> CL11
    b[17] = 0x78                # tWR 15 ns
    b[18] = 0x6E                # tRCD 13.75 ns
    b[19] = 0x28                # tRRD 5 ns
    b[20] = 0x6E                # tRP 13.75 ns
    b[21] = 0x11                # tRAS upper=1, tRC upper=1
    b[22] = 0x18                # tRAS 35 ns
    b[23] = 0x86                # tRC 48.75 ns
    _set_u16(b, 24, 0x0820)     # tRFC 260 ns
    b[26] = 0x28                # tWTR 5 ns
    b[27] = 0x20                # tRTP 4 ns
    b[28] = 0x00
    b[29] = 0xC8                # tFAW 25 ns
    b[34:39] = b"\x00" * 5
    b[117:119] = bytes([0x80, 0xAD])   # module: SK Hynix
    b[119] = 0x01
    b[120], b[121] = 0x24, 0x12
    b[122:126] = bytes.fromhex("CAFEBABE")
    _ascii(b, 128, 18, "SYNTH DDR3 4GB")
    b[146], b[147] = 0x12, 0x00
    b[148:150] = bytes([0x80, 0xCE])   # DRAM: Samsung
    _set_u16(b, 126, crc16_xmodem(bytes(b[:117])))
    return bytes(b)
