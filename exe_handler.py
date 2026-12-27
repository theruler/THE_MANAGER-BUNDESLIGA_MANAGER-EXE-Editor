import hashlib
import re
import struct

MATCH_FLAG_TYPES = {
    "3v": {
        "3v1": "B8EE0050B86A0050B90100",
        "3v2": "B8EE0050B8D40050B9010051B96B00",
        "3v3": "B8EE0050B83E0150B8010050B8D500",
    },
    "3h": {
        "3h1": "B84F0050B83E0150B90100",
        "3h2": "B8A00050B83E0150B9500051B90100",
        "3h3": "B8EE0050B83E0150B8A10050B80100",
    },
    }

_1st_LEAGUE_TEAMS = {
    "20": (
        "01010100141414002626260004040400"
        "??000004001428????131427283B3CFF"
        "????????????07700700077007070800"
        "07000706077007070770070008010706"
        "07000700087007000770070007000000"
        "00000000000000000000000000070700"
        "07000700077008000770070007000700"
        "07000770070007700700070108000700"
        "070000000000"
    ),
    "18": (
        "01010100121414002226260003040400"
        "??000004001226????11122526393AFF"
        "????????????07700700077007060800"
        "07000706077007070770070008010706"
        "07000706087007000770070000000000"
        "00000000000000000000000000000000"
        "00070700077008070770070607000700"
        "07000770070007700700070008000700"
        "071010000000"
    ),
    }

# BUNDESLIGA MANAGER PROFESSIONAL: the "Pausa invernale" window.
# The game keeps a day counter C (days since 29 July, calendar slot s <-> C = 7*(s//2) + 4*(s%2)).
# The break is "active" when  START + 7*N < C < 207 - 14*N  (N = byte at DS:0x224D).
# The same test is repeated in 5 places of the code (message + player development + other routines);
# the constants must follow the calendar, otherwise the break is flagged on matchdays / after the restart.
#   18 teams (German calendar): last matchday slot 36 (2 Dec), restart slot 59 (21 Feb) -> 130 .. 207
#   20 teams (Italian calendar): last matchday slot 38 (9 Dec), restart slot 55 (7 Feb)  -> 137 .. 193
# Every entry is the 16-bit immediate of an `add ax, imm16` (start) or `sub ax, imm16` (end).
_PRO_WINTER_START_SITES = (0x2460D, 0x15873, 0x1593E, 0x15CB3)
_PRO_WINTER_START_SITE_B = 0x8EF4        # same test, the original uses START-2 here
_PRO_WINTER_END_SITES = (0x24632, 0x15892, 0x1595D, 0x15CD2, 0x8F13)


def _winter_break_patches(start, end, start_sites=_PRO_WINTER_START_SITES,
                          start_site_b=_PRO_WINTER_START_SITE_B, end_sites=_PRO_WINTER_END_SITES):
    imm = lambda v: struct.pack("<H", v).hex().upper()
    patches = [(off, imm(start)) for off in start_sites]
    patches.append((start_site_b, imm(start - 2)))
    patches += [(off, imm(end)) for off in end_sites]
    return tuple(patches)

def read_start_money_pair(data: bytes, offsets: tuple[int, int]) -> tuple[int, int]:
    vals: list[int] = []
    for off in offsets:
        if off < 0 or off + 8 > len(data):
            vals.append(0)
            continue
        lo = struct.unpack_from("<H", data, off)[0]
        hi = struct.unpack_from("<H", data, off + 7)[0]
        vals.append((hi << 16) | lo)
    return (vals[0], vals[1])


def patch_start_money(data: bytearray, offsets: tuple[int, int], values: tuple[int, int]) -> int:
    patched = 0
    for idx, off in enumerate(offsets):
        if idx >= len(values):
            break
        val = max(0, min(0xFFFFFFFF, int(values[idx])))
        if off < 0 or off + 8 > len(data):
            continue
        lo = val & 0xFFFF
        hi = (val >> 16) & 0xFFFF
        cur_lo = struct.unpack_from("<H", data, off)[0]
        cur_hi = struct.unpack_from("<H", data, off + 7)[0]
        if cur_lo != lo:
            struct.pack_into("<H", data, off, lo)
            patched += 2
        if cur_hi != hi:
            struct.pack_into("<H", data, off + 7, hi)
            patched += 2
    return patched

# Per-league flag array at teams.offset + 0x10 (DS:0x226A + league; masked '??' in _1st_LEAGUE_TEAMS).
# German stock: 01 00 00 (league 1 has the end-of-season extra match, the calendar codes 0x10 in slots 91/92).
# English/Italian stock: 00 00 00, and the calendar has no 0x10 slots. 20 teams = English championship -> 00.
_PRO_LEAGUE_FLAG_OFFSET = 0x55A4A
_PRO_LEAGUE_FLAG = {"18": "01", "20": "00"}

# "Last match before the winter break" start-of-day message (file 0x1B1D2..0x1B1EB): fires when
# day-of-month == 2 (+1 in the special year: ax = cond + 2) and month == 11 (December), both hard-coded.
# The block `mov ax,1 / jmp / sub ax,ax / inc ax / inc ax` is rewritten so that the day is 9 (+1): the last
# matchday of the 20-team calendar is 9 Dec (slot 38). Same length (10 bytes), so it is fully reversible.
_PRO_LAST_MATCH_MSG_OFFSET = 0x1B1E2
_PRO_LAST_MATCH_MSG = {
    "18": "B80100EB022BC0404099",   # mov ax,1; jmp +2; sub ax,ax; inc ax; inc ax; cdq   -> day 2 / 3
    "20": "B80A00EB04B8090090" "99",  # mov ax,10; jmp +4; mov ax,9; nop; cdq              -> day 9 / 10
}

_PRO_WINTER_BREAK = {
    k: _winter_break_patches(*se) + ((_PRO_LEAGUE_FLAG_OFFSET, _PRO_LEAGUE_FLAG[k]),
                                     (_PRO_LAST_MATCH_MSG_OFFSET, _PRO_LAST_MATCH_MSG[k]))
    for k, se in (("18", (130, 207)), ("20", (137, 193)))
}


_MAX_FRAMES = {
    "256": (0xA1, 0x90),
    "128": (0xA0, 0x98),
    }


GAME_PROFILES = {
    "THE MANAGER (ITALIAN)": {
        "ds_start": 0x53CE0,
        "base_const": bytes.fromhex("F64C"),
        "ptr_ranges": [
            (0x543DC, 0x54474), (0x5511C, 0x55148), (0x5514A, 0x5518A),
            (0x55190, 0x5536C), (0x55370, 0x55438), (0x58526, 0x58686),
            (0x5868E, 0x589A0), (0x58932, 0x58F7E), (0x5D1AC, 0x5D364),
        ],
        "valid_ranges": [(0x5456E, 0x55088), (0x55444, 0x58525), (0x5890A, 0x58932), (0x59632, 0x5D191)],
        "code_ptrs":   [(0x2E3BB, 0x5890A), (0x2E402, 0x5891E)],
        "fixed_strings": [(0x55438, 11)],
        "code_year": 0x12AF2,
        "start_money": (0x133B6, 0x133D4),
        "code_year_max": [(0x131ac, 0x20544, 0x207a8, 0x2d75f, 0x39b82), (0x0833)],
        "code_year-1963": (0x12AE8, 0x310d6),
        "code_year+1": (0x10F93, 0x11117, 0x12d5a, 0x13008, 0x130aa, 0x1312a, 0x13171, 0x132ce, 0x1342e, 0x2a299, 0x3B675),
        "code_year+3": (0x131c1, 0x13209, 0x13388, 0x13c6a, 0x3B68b),
        "region_offset": 0x5508A,
        "points_offset": 0x550AD,
        "subst_gk_offset": 0x23ee0,
        "subst_offset": 0x23ee6,
        "teams": {
            "offset": 0x55096,
            "number": _1st_LEAGUE_TEAMS,
        },
        "wdl_map": 0x550b6,
        "match_flag": {
            "detect_offset": 0x9fe0,
            "color_offsets": (0x9fe1, 0xa007, 0xa030),
            "band_offsets": (0x9fe3, 0xa009, 0xa032),
            "font_color_offset": 0xa084,
            "types": MATCH_FLAG_TYPES,
        },
        "range_font_defaults": {0: "FLOW.FON", 1: "FLOW.FON", 2: "MICRO4.FON", 3: "MICRO4.FON"},
        "immutable_signature": {
            "header_size": 0x6D80,
            "relocation_table_offset": 0x1C,
            "relocation_count": 7000,
            "relocation_topology_sha256": [
                "95235ED9EEB658148E86843DC0381D846BB8FFD91C0515850EE23D590588ED15",  # original MZ
                "BD94929F6723F899244CB19BDF077AB36E8693126F311F64091468D6DECD5DC3",  # decompressed by EXEPACK
            ],
            "entry_cs": 0x3A45,
            "entry_ip": 0x0018,
            "diagnostic_stack_ss": 0x578D,
            "diagnostic_stack_sp": 0x1000,
            "code_anchors": (
                (0x0F753, "55 8B EC B8 0A 00 9A C8 02 ?? ?? 2A C0 50 B9 EF 00 51 B9 3F 01 51 B9 2B 00 51 2B C9 51 8E 06 AA"),
                (0x1F7B7, "55 8B EC B8 68 00 9A C8 02 ?? ?? 57 56 8E 06 2A"),
                (0x228E0, "55 8B EC B8 0E 00 9A C8 02 ?? ?? 56 C6 46 FA 00"),
            ),
        },
    },
    "BUNDESLIGA MANAGER PROFESSIONAL": {
        "ds_start": 0x537E0,
        "base_const": bytes.fromhex("B34C"),
        "ptr_ranges": [
            (0x53EDC, 0x53F74), (0x55AC0, 0x56174), (0x5617C, 0x56184),
            (0x581F4, 0x58226), (0x58248, 0x58884), (0x5C8B2, 0x5CA6A),
        ],
        "valid_ranges": [(0x5406E, 0x55A2C), (0x5618A, 0x581F3), (0x58226, 0x58247), (0x58D38, 0x5C897)],
        "code_ptrs":   [(0x2DEB3, 0x58226), (0x2DEFA, 0x58236)],
        "fixed_strings": [(0x56174, 8)],
        "code_year": 0x12A18,
        "training_chars": 0x56184,
        "start_money": (0x132DC, 0x132FA),
        "code_year_max": [(0x130d2, 0x2d257, 0x3967a), (0x0833)],
        "code_year-1963": (0x12A0E, 0x30bce),
        "code_year+1": (0x10EB9, 0x1103D, 0x12C80, 0x12F2E, 0x12FD0, 0x13050, 0x13097, 0x131F4, 0x13354, 0x29D91, 0x3B16D),
        "code_year+3": (0x130E7, 0x1312F, 0x132AE, 0x13B90, 0x3B183),
        "region_offset": 0x55A2E,
        "points_offset": 0x55A51,
        "subst_gk_offset": 0x23a06,
        "subst_offset": 0x23a0c,
        "teams": {
            "offset": 0x55A3A,
            "number": _1st_LEAGUE_TEAMS,
            "winter_break": _PRO_WINTER_BREAK,
        },
        "tore_255": {
            "tore_offsets": (0x134a8, 0x136b3, 0x1b83b, 0x1b8db, 0x1bed7, 0x1bf09, 0x1bfb3),
            "tore_code": _MAX_FRAMES,
        },
        "wdl_map": 0x55a5a,
        "match_flag": {
            "detect_offset": 0x9f10,
            "color_offsets": (0x9f11, 0x9f37, 0x9f60),
            "band_offsets": (0x9f13, 0x9f39, 0x9f62),
            "font_color_offsets": (0x9fb4, 0x2104b, 0x210e1, 0x21159, 0x21102, 0x21093, 0xd3eb, 0xd444, 0xd479, 0xd4ac, 0xd754, 0xd789, 0xd7d5, 0xd80a, 0xd8bb),
            "types": MATCH_FLAG_TYPES,
        },
        "range_font_defaults": {0: "FLOW.FON", 1: "FLOW.FON", 2: "MICRO4.FON", 3: "MICRO4.FON"},
        "credits": {
            # The four loops keep their original counts and screen coordinates.
            # Each loop now asks the small in-DS helper for the Nth NUL-terminated
            # string starting at the group's base offset.
            "xor_key": 0xC8,
            "pool_start_ds": 0x50A4,
            "pool_end_ds": 0x5235,
            "helper_ds": 0x9615,
            "legacy_helper_ds": 0x5235,
            "pool_capacity": 0x191,  # 401 bytes; helper is stored in a separate unused DS gap.
            "data_segment": 0x4CB3,
            "legacy_helper_code": bytes.fromhex(
                "9C FC 51 56 8B F0 8B 4E FA E3 08 2E AC 0A C0 75 FA E2 F8 "
                "8B C6 5E 59 9D 5B 5A 50 52 53 CB"
            ),
            "helper_code": bytes.fromhex(
                "9C FC 83 FF 01 75 40 50 53 51 52 56 06 89 E3 "
                "36 8B 47 0E 36 8B 57 10 8E C2 89 C3 83 C3 3D "
                "89 C6 83 C6 2C 26 8A 04 30 E4 06 8E 06 B0 9A "
                "26 8B 0E 28 2F 26 8B 16 2A 2F 07 50 52 51 "
                "26 FF 1F 83 C4 06 07 5E 5A 59 5B 58 FC 51 56 "
                "89 C6 8B 4E FA E3 08 2E AC 84 C0 75 FA E2 F8 "
                "89 F0 5E 59 9D 5B 5A 59 5F 51 50 52 53 CB"
            ),
            # Broken compact FIX6/FIX7 helper signature, recognized only so
            # existing EXEs can be read and migrated back to the relocation-safe
            # 103-byte helper above on the next Credits commit.
            "compact_helper_code": bytes.fromhex(
                "9C FC 09 FF 74 2F 83 7E FA 00 75 29 "
                "50 53 51 52 56 06 8B C7 88 E0 30 E4 50 "
                "8E 06 B0 9A 26 FF 36 2A 2F 26 FF 36 28 2F "
                "9A 91 0C 6B 07 83 C4 06 07 5E 5A 59 5B 58 "
                "FC 51 56 89 C6 8B 4E FA E3 08 2E AC 84 C0 "
                "75 FA E2 F8 89 F0 5E 59 9D 5B 5A 59 5F "
                "51 50 52 53 CB"
            ),
            "charmap_overrides": {"5d": "Ü", "7c": "Ö", "7d": "ü"},
            "groups": {
                "top_labels": {
                    "count": 3, "legacy_start_ds": 0x50A4,
                    "legacy_stride": 0x11, "legacy_slot_size": 0x11,
                    "code_site": 0x164BA, "code_length": 14,
                    "relocation_delta": 10,
                    "legacy_code": bytes.fromhex("B8 11 00 F7 6E FA 05 A4 50 B9 B3 4C 51 50"),
                },
                "top_names": {
                    "count": 2, "legacy_start_ds": 0x50D8,
                    "legacy_stride": 0x0D, "legacy_slot_size": 0x0D,
                    "code_site": 0x1650B, "code_length": 14,
                    "relocation_delta": 10,
                    "legacy_code": bytes.fromhex("B8 0D 00 F7 6E FA 05 D8 50 B9 B3 4C 51 50"),
                },
                "labels": {
                    # The editor always exposes seven labels. Original fixed-slot
                    # EXEs contain six; the packed format supports all seven.
                    "count": 7, "legacy_count": 6,
                    "legacy_start_ds": 0x50F2,
                    "legacy_stride": 0x0C, "legacy_slot_size": 0x0C,
                    "code_site": 0x1655B, "code_length": 14,
                    "relocation_delta": 10,
                    "count_site": 0x1658F, "legacy_count_value": 6,
                    "legacy_code": bytes.fromhex("B8 0C 00 F7 6E FA 05 F2 50 B9 B3 4C 51 50"),
                },
                "names": {
                    "count": 7, "legacy_start_ds": 0x513A,
                    "legacy_stride": 0x20, "legacy_slot_size": 0x20,
                    "code_site": 0x165AC, "code_length": 15,
                    # This call site has its existing MZ relocation at +11,
                    # one byte later than the other three call sites.
                    "relocation_delta": 11,
                    "helper_call_padding": 4,
                    "legacy_code": bytes.fromhex("B1 05 8B 46 FA D3 E0 05 3A 51 B9 B3 4C 51 50"),
                },
            },
            "group_order": ("top_labels", "top_names", "labels", "names"),
            "footer": {
                "count": 1, "legacy_start_ds": 0x521A,
                "legacy_slot_size": 0x3B, "pointer_site": 0x16612,
            },
            "font_values": {"FLOW.FON": 1, "MICRO4.FON": 2},
            "font_sites": {"main": 0x16489, "footer": 0x165E5},
        },
        "immutable_signature": {
            "header_size": 0x6CB0,
            "relocation_table_offset": 0x1C,
            "relocation_count": [6946,6940,6936],
            "relocation_topology_sha256": [
                "8D0F8560784383D50D92DB5902B9ABF4ADA29D34035CD6FE18F14E2EEE29611E",
                "7A3E76BF470E0CC8F760A9BB231BC25EEDBA7E70EFEA434BD0F810FBC4155AE1", # patch conceded points in history with 3 points rule
                "A5D451E0485445E161CBC1118FA3D68FC95BCAF0F661B39E6F46E46DB2208211", # patch labels like Amiga's screens + internal scene playback
                "E6FF7320C886E1C592EC598532B07933E31C70F5BD3F7E0FF32A7FABDBBE2547", # patch options lines
            ],
            "entry_cs": 0x3A01,
            "entry_ip": 0x0016,
            "diagnostic_stack_ss": 0x5709,
            "diagnostic_stack_sp": 0x1000,
            "code_anchors": (
                (0x0F749, "55 8B EC B8 0A 00 9A C6 02 ?? ?? 2A C0 50 B9 EF 00 51 B9 3F 01 51 B9 2B 00 51 2B C9 51 8E 06 B0"),
                (0x1FFFA, "55 8B EC B8 02 00 9A C6 02 ?? ?? 8E 06 20 9E B0"),
                (0x242CF, "55 8B EC B8 4A 00 9A C6 02 ?? ?? 8E 06 AA 9E 26"),
            ),
        },
    },
    "THE MANAGER (ENGLISH)": {
        "ds_start": 0x52320,
        "base_const": bytes.fromhex("694B"),
        "ptr_ranges": [
            (0x535E0, 0x535FC), (0x535FE, 0x53646), (0x5364C, 0x538F4),
            (0x56182, 0x562BA), (0x562EA, 0x56566), (0x56582, 0x56AB6),
            (0x56CB8, 0x56DCC), (0x5ADE8, 0x5AFA0),
        ],
        "valid_ranges": [(0x52B9A, 0x5354C), (0x538FC, 0x56182), (0x56566, 0x56582), (0x5726E, 0x5ADCD)],
        "code_ptrs": [(0x2E16B, 0x56566), (0x2E1B2, 0x56574)],
        "fixed_strings": [(0x538F4, 8)],
        "code_year": 0x128A2,
        "start_money": (0x13166, 0x13184),
        "code_year_max": [(0x12f5c, 0x202f4, 0x20558, 0x2d50f, 0x39932), (0x0833)],
        "code_year-1963": (0x12898, 0x30e86),
        "code_year+1": (0x10d43, 0x10ec7, 0x12b0a, 0x12db8, 0x12e5a, 0x12eda, 0x12f21, 0x1307e, 0x131de, 0x2a049, 0x3B425),
        "code_year+3": (0x12f71, 0x12fb9, 0x13138, 0x13a1a, 0x3B43b),
        "region_offset": 0x5354E,
        "points_offset": 0x53571,
        "subst_gk_offset": 0x23c90,
        "subst_offset": 0x23c96,
        "teams": {
            "offset": 0x5355A,
            "number": _1st_LEAGUE_TEAMS,
        },
        "wdl_map": 0x5357a,
        "match_flag": {
            "detect_offset": 0x9ef0,
            "color_offsets": (0x9ef1, 0x9f17, 0x9f40),
            "band_offsets": (0x9ef3, 0x9f19, 0x9f42),
            "font_color_offset": 0x9f94,
            "types": MATCH_FLAG_TYPES,
        },
        "range_font_defaults": {0: "FLOW.FON", 1: "FLOW.FON", 2: "MICRO4.FON", 3: "MICRO4.FON"},
        "immutable_signature": {
            "header_size": 0x6C90,
            "relocation_table_offset": 0x1C,
            "relocation_count": 6941,
            "relocation_topology_sha256": "802345DB9DD9B8E6C161D36B570BBBE33F4BC14A8753F89F368571DFD6B538BE",
            "entry_cs": 0x3A23,
            "entry_ip": 0x0016,
            "diagnostic_stack_ss": 0x555F,
            "diagnostic_stack_sp": 0x1000,
            "code_anchors": (
                (0x0F5F3, "55 8B EC B8 0A 00 9A C6 02 ?? ?? 2A C0 50 B9 EF 00 51 B9 3F 01 51 B9 2B 00 51 2B C9 51 8E 06 A4"),
                (0x1F657, "55 8B EC B8 68 00 9A C6 02 ?? ?? 57 56 8E 06 24"),
                (0x245A7, "55 8B EC B8 4A 00 9A C6 02 ?? ?? 8E 06 AE 98 26"),
            ),
        },
    },
    "THE MANAGER (FRENCH)": {
        "ds_start": 0x53CB0,
        "base_const": bytes.fromhex("F64C"),
        "ptr_ranges": [
            (0x543AC, 0x54444), (0x55148, 0x55172), (0x55174, 0x55390),
            (0x55394, 0x55460), (0x58348, 0x5847c), (0x584ac, 0x58720),
            (0x58740, 0x58d8c), (0x5cfcc, 0x5d184),
        ],
        "valid_ranges": [(0x5453E, 0x550b4), (0x55468, 0x58347), (0x58720, 0x58740), (0x59452, 0x5cfb1)],
        "code_ptrs":   [(0x2E38B, 0x58720), (0x2E3d2, 0x58730)],
        "fixed_strings": [(0x55460, 8)],
        "code_year": 0x12AC2,
        "start_money": (0x13386, 0x133A4),
        "code_year_max": [(0x1317c, 0x20514, 0x20778, 0x2d72f, 0x39b52), (0x0833)],
        "code_year-1963": (0x12Ab8, 0x310a6),
        "code_year+1": (0x10F63, 0x110e7, 0x12d2a, 0x12fd8, 0x1307a, 0x130fa, 0x13141, 0x1329e, 0x133fe, 0x2a269, 0x3B645),
        "code_year+3": (0x13191, 0x131d9, 0x13358, 0x13c3a, 0x3B65b),
        "region_offset": 0x550B6,
        "points_offset": 0x550d9,
        "subst_gk_offset": 0x23eb0,
        "subst_offset": 0x23eb6,
        "teams": {
            "offset": 0x550c2,
            "number": _1st_LEAGUE_TEAMS,
        },
        "wdl_map": 0x550e2,
        "match_flag": {
            "detect_offset": 0x9fb0,
            "color_offsets": (0x9fb1, 0x9fd7, 0xa000),
            "band_offsets": (0x9fb3, 0x9fd9, 0xa002),
            "font_color_offset": 0xa054,
            "types": MATCH_FLAG_TYPES,
        },
        "range_font_defaults": {0: "FLOW.FON", 1: "FLOW.FON", 2: "MICRO4.FON", 3: "MICRO4.FON"},
        "immutable_signature": {
            "header_size": 0x6D50,
            "relocation_table_offset": 0x1C,
            "relocation_count": 6986,
            "relocation_topology_sha256": [
                "03D7AC04A1F4AA837A0776B701AEA019D955577B937178882D9DF52307D87A75",  # original MZ
                "FB17C5F60EE0F8901A5273E077B53564AD5372D7ACC79E30EE2D5E8A82BA76B3",  # decompressed by EXEPACK
            ],
            "entry_cs": 0x3A45,
            "entry_ip": 0x0018,
            "diagnostic_stack_ss": 0x5772,
            "diagnostic_stack_sp": 0x1000,
            "code_anchors": (
                (0x0F753, "55 8B EC B8 0A 00 9A C8 02 ?? ?? 2A C0 50 B9 EF 00 51 B9 3F 01 51 B9 2B 00 51 2B C9 51 8E 06 FA"),
                (0x1F7B7, "55 8B EC B8 68 00 9A C8 02 ?? ?? 57 56 8E 06 7A"),
                (0x228E0, "55 8B EC B8 0E 00 9A C8 02 ?? ?? 56 C6 46 FA 00"),
            ),
        },
    },
}

EXE_FONT_PROFILES = {
    "BUNDESLIGA MANAGER PROFESSIONAL": {
        "base_addr": 0x3C770,
        "fonts": {
            "NORMAL.FON": {"type": "dynamic", "rows": 16, "ptr_start": 0x3CF64, "ptr_end": 0x3D022, "glyph_start": 0x3D022, "glyph_end": 0x3D5CE, "num_ptrs": 95, "ascii_start": 0x20},
            "FLOW.FON":   {"type": "fixed",   "rows": 8,  "bytes_per_char": 9, "ptr_start": 0x3D930, "ptr_end": 0x3D9EE, "glyph_start": 0x3D9EE, "glyph_end": 0x3DD18, "num_ptrs": 95, "ascii_start": 0x20},
            "MICRO4.FON": {"type": "fixed",   "rows": 6,  "bytes_per_char": 7, "ptr_start": 0x3D5DA, "ptr_end": 0x3D698, "glyph_start": 0x3D698, "glyph_end": 0x3D92A, "num_ptrs": 95, "ascii_start": 0x20},
        },
    },
    "THE MANAGER (ITALIAN)": {
        "base_addr": 0x3CC80,
        "fonts": {
            "NORMAL.FON": {"type": "dynamic", "rows": 16, "ptr_start": 0x3D46E, "ptr_end": 0x3D52C, "glyph_start": 0x3D52C, "glyph_end": 0x3DAD8, "num_ptrs": 95, "ascii_start": 0x20},
            "FLOW.FON":   {"type": "fixed",   "rows": 8,  "bytes_per_char": 9, "ptr_start": 0x3DE43, "ptr_end": 0x3DF01, "glyph_start": 0x3DF01, "glyph_end": 0x3E22B, "num_ptrs": 95, "ascii_start": 0x20},
            "MICRO4.FON": {"type": "fixed",   "rows": 6,  "bytes_per_char": 7, "ptr_start": 0x3DAE4, "ptr_end": 0x3DBA4, "glyph_start": 0x3DBA4, "glyph_end": 0x3DE3D, "num_ptrs": 96, "ascii_start": 0x20},
        },
    },
    "THE MANAGER (ENGLISH)": {
        "base_addr": 0x3CA30,
        "fonts": {
            "NORMAL.FON": {"type": "dynamic", "rows": 16, "ptr_start": 0x3D102, "ptr_end": 0x3D1C0, "glyph_start": 0x3D1C0, "glyph_end": 0x3D77D, "num_ptrs": 95, "ascii_start": 0x20},
            "FLOW.FON":   {"type": "fixed",   "rows": 8,  "bytes_per_char": 9, "ptr_start": 0x3DB2B, "ptr_end": 0x3DBE9, "glyph_start": 0x3DBEB, "glyph_end": 0x3DF15, "num_ptrs": 95, "ascii_start": 0x20},
            "MICRO4.FON": {"type": "fixed",   "rows": 6,  "bytes_per_char": 7, "ptr_start": 0x3D789, "ptr_end": 0x3D849, "glyph_start": 0x3D85B, "glyph_end": 0x3DAF4, "num_ptrs": 96, "ascii_start": 0x20},
        },
    },
    "THE MANAGER (FRENCH)": {
        "base_addr": 0x3Cc50,
        "fonts": {
            "NORMAL.FON": {"type": "dynamic", "rows": 16, "ptr_start": 0x3D43e, "ptr_end": 0x3D4fc, "glyph_start": 0x3D4fc, "glyph_end": 0x3Daa8, "num_ptrs": 95, "ascii_start": 0x20},
            "FLOW.FON":   {"type": "fixed",   "rows": 8,  "bytes_per_char": 9, "ptr_start": 0x3De13, "ptr_end": 0x3Ded1, "glyph_start": 0x3Ded1, "glyph_end": 0x3e1fb, "num_ptrs": 95, "ascii_start": 0x20},
            "MICRO4.FON": {"type": "fixed",   "rows": 6,  "bytes_per_char": 7, "ptr_start": 0x3Dab4, "ptr_end": 0x3Db74, "glyph_start": 0x3Db74, "glyph_end": 0x3De0d, "num_ptrs": 96, "ascii_start": 0x20},
        },
    },
}

# --------------------------------------------------------------------------
# Bundesliga Manager Hattrick: DOS/4GW "LE" executables (32-bit, not MZ-relocated).
# Strings are referenced through LE fixup records; moving a string only needs the
# target (object, offset) of its fixups to be patched.  Offsets below are FILE offsets.
# --------------------------------------------------------------------------
BMH_EXE_PROFILES = {
    "BUNDESLIGA MANAGER HATTRICK (GERMAN)": {
        "format": "le",
        "label": "Bundesliga Manager Hattrick (GER)",
        "filename": "bmh.exe",
        "blk": "TEXTD.BLK",
        "lang": "GER",
        "le_offset": 0x2C80,
        # (base, virtual size, flags, first page, page count)
        "objects": (
            (0x10000, 0x6B000, 0x2045, 1, 107),
            (0x80000, 0x1000, 0x2045, 108, 1),
            (0x90000, 0x31, 0x45, 109, 1),
            (0xA0000, 0x20840, 0x2043, 110, 12),
        ),
        "fixup_count": 12219,
        # sha256 over the sorted (source linear address, source type) pairs; invariant to
        # string relocation because only fixup TARGETS are ever patched.
        "fixup_sources_sha256": "92E1E16C5A125E98ADE99B1EC26364159E8DC3490DE12A8BE63E4DE9BCBF2BD3",
        "string_object": 4,
        "string_ranges": [(0x87C0F, 0x8874F), (0x88C5C, 0x891C8)],   # inclusive, last byte = NUL
        # not translatable: char tables, syllables, file names, fopen modes, version, devices...
        "locked_ranges": [
            (0x87E40, 0x87ED6), (0x87EDA, 0x87EF1), (0x88746, 0x8874F),
            (0x88FE8, 0x89003), (0x89080, 0x8908E), (0x89097, 0x8909A),
            (0x89189, 0x891C8),
        ],
        # Free space: the tail of the object-3 page (a 0x31-byte interrupt stub inside a 4 KiB
        # page).  It is 0x00 in the file, never referenced by any fixup, and right before the
        # string object.  A fixup record keeps its 7-byte size: only object+offset change.
        "cave": {"object": 3, "start": 0x40, "end": 0x1000},
        # anchors sit on NON-translatable data only, so an already translated EXE is still recognised
        "anchors": (
            (0x87E75, b"sch\x00ch\x00sp\x00bl\x00pl\x00"),
            (0x87EDA, b"KRON_FBM\x00kleinbilder/23\x00"),
            (0x88FE8, b"M3PC.COL\x00"),
            (0x891AA, b"trackdisk.device\x00DF0\x00Workbench\x00"),
        ),
    },
}


BMH_EXE_PROFILES["BUNDESLIGA MANAGER HATTRICK (ENGLISH)"] = {
    # FLTD.EXE: Doug Huffman DOS extender (two MZ headers, NO LE tables).  The 32-bit image starts
    # at file offset 0x496D = linear address 0; a string pointer is a plain u32 equal to
    # (file offset - 0x496D).  There are no fixups, so every pointer slot was located once with a
    # disassembler (push/mov immediates, lea, data pointer tables) and is listed below.  Slots whose
    # string is also used as a table/index, text with control bytes and pure punctuation are NOT listed.
    "label": "Bundesliga Manager Hattrick (ENG)",
    "filename": "fltd.exe",
    "blk": "TEXTE.BLK",
    "lang": "ENG",
    "format": "flat",
    "file_size": 0x7C015,
    "image_file_base": 0x496D,
    "string_object": 1,
    "string_ranges": [(0x7086D, 0x733FB)],
    "locked_ranges": [
        (0x70ED9, 0x70EE8), (0x70F2D, 0x70F4B), (0x70F7D, 0x70F8D), (0x70F8F, 0x70FED),
        (0x71089, 0x7108D), (0x710D0, 0x710EB), (0x71A11, 0x71A19), (0x71A1F, 0x71A28),
    ],
    # No provably free space exists in this build: the BSS starts exactly at the end of the image
    # (the C startup clears 0x776A8..0x89A80) and every zero run lies inside tables used by the code.
    # Strings may therefore only be re-arranged inside the space of the listed strings.  To use an
    # area you verified yourself, set {"object": 1, "start": <image address>, "end": <image address>}.
    "cave": None,
    "code_range": (0x496D, 0x70000),
    "code_sha256": "4C19059045B02F3A7884F46DFA1A46E4D43DB55577ABD54A621DB4CC2D9E3DF8",
    "anchors": (
        (0x7D1, b"Fatal error reading disk$DOS extender Copyright 1991-1994 by Doug Huffman"),
        (0x70F8F, b"sch\x00ch\x00sp\x00bl\x00pl\x00"),
        (0x710D0, b"KRON_FBM\x00"),
        (0x710DD, b"kleinbilder/23\x00"),
        (0x71A1F, b"DF0:\x00DF1:\x00"),
    ),
    "pointer_slots": (
        0xD483, 0x1175F, 0x24806, 0x2710C, 0x28EEC, 0x29ADA, 0x2CD6F, 0x2CD85, 0x39311, 0x40398,
            0x46C80, 0x4B6F4, 0x70D2D, 0x70D59, 0x70D79, 0x70DA9, 0x70DC1, 0x70DCD, 0x70E8D, 0x70E91,
            0x70E95, 0x70E99, 0x70E9D, 0x70EA1, 0x70EA5, 0x70EA9, 0x70EAD, 0x70EB5, 0x70EB9, 0x70EBD,
            0x70EC1, 0x70EC5, 0x70EC9, 0x7191D, 0x71921, 0x71925, 0x71929, 0x7192D, 0x71931, 0x71935,
            0x71939, 0x7193D, 0x71941, 0x71945, 0x71949, 0x7194D, 0x71951, 0x71955, 0x71959, 0x7195D,
            0x71961, 0x71965, 0x71969, 0x7196D, 0x71971,
    ),
}


# Original extents (file offsets, end exclusive) of the translatable strings: text + NUL + zero padding.
# They are the space strings may be laid out in; kept in the profile so that the free space is still
# known after an EXE was saved (a string that moved leaves zeros nobody points at any more).
BMH_EXE_PROFILES["BUNDESLIGA MANAGER HATTRICK (GERMAN)"]["slot_regions"] = (
    (0x87C0F, 0x87C40), (0x87C41, 0x87C5C), (0x87C5D, 0x87E40), (0x87ED7, 0x87EDA),
    (0x87EF2, 0x88746), (0x88C5C, 0x88C74), (0x88C75, 0x88CF6), (0x88CF7, 0x88D60),
    (0x88D61, 0x88D8A), (0x88D8B, 0x88DE8), (0x88DE9, 0x88F7D), (0x88F7E, 0x88FDC),
    (0x88FDD, 0x88FE8), (0x89004, 0x8900F), (0x89010, 0x89034), (0x8903C, 0x89055),
    (0x89056, 0x89080), (0x8908F, 0x89097), (0x8909B, 0x8911A), (0x8911B, 0x89120),
    (0x89121, 0x89124), (0x89134, 0x89187),
)

BMH_EXE_PROFILES["BUNDESLIGA MANAGER HATTRICK (ENGLISH)"]["slot_regions"] = (
    (0x7086D, 0x70881), (0x70C35, 0x70C51), (0x70CE9, 0x70D2D), (0x70D31, 0x70D59),
    (0x70D5D, 0x70D79), (0x70D7D, 0x70DA9), (0x70DAD, 0x70DC1), (0x70DC5, 0x70DCD),
    (0x70DD1, 0x70E3B), (0x70E3D, 0x70E89), (0x710F2, 0x7191D), (0x7222A, 0x72231),
    (0x7226B, 0x72271), (0x7228E, 0x722E1), (0x722FD, 0x72342), (0x72419, 0x72426),
    (0x728FE, 0x7296D), (0x72AF5, 0x72B1D), (0x72C7C, 0x72C85), (0x72E87, 0x72E8C),
)

# Same German build, version V3.7 (BMH_1.exe): identical texts, offsets and free space; only the
# version string, some code and one fixup (not a string pointer) differ, hence the other signature.
BMH_EXE_PROFILES["BUNDESLIGA MANAGER HATTRICK (GERMAN V3.7)"] = dict(
    BMH_EXE_PROFILES["BUNDESLIGA MANAGER HATTRICK (GERMAN)"],
    filename="bmh_1.exe",
    fixup_count=12220,
    fixup_sources_sha256="F2DC19F48253510F516EEEE2D6B842D1E9D793E797A35837574A5EDEF48F25FD",
)


def read_u16(data, offset):
    return struct.unpack_from("<H", data, offset)[0]

def write_u16(buf, offset, value):
    struct.pack_into("<H", buf, offset, value)

def find_exepack_vars(data):
    header_para = read_u16(data, 0x08)
    init_CS     = read_u16(data, 0x16)
    stub_file   = header_para * 16 + init_CS * 16

    for sig_off in (0x10, 0x0e):
        vs = stub_file
        if vs + sig_off + 2 <= len(data) and data[vs + sig_off:vs + sig_off + 2] == b'RB':
            return vs, sig_off

    pos = data.find(b'RB')
    while pos != -1:
        for sig_off in (0x10, 0x0e):
            vs = pos - sig_off
            if vs < header_para * 16 or vs + sig_off + 2 > len(data):
                continue
            exepack_size = read_u16(data, vs + 0x06)
            dest_len     = read_u16(data, vs + 0x0c)
            stub_fixed   = sig_off + 2 + 0x105 + 0x16
            if exepack_size > stub_fixed and 0 < dest_len < 0xFFFF:
                return vs, sig_off
        pos = data.find(b'RB', pos + 1)

    raise ValueError("EXEPACK signature 'RB' not found")


def decompress_exepack(packed, unpacked_size):
    out = bytearray(unpacked_size)
    src = len(packed) - 1
    dst = unpacked_size - 1

    while src >= 0 and packed[src] == 0xFF:
        src -= 1

    while src >= 0:
        cmd = packed[src]; src -= 1
        op      = cmd & 0xFE
        is_last = cmd & 0x01

        if op == 0xB0:
            if src < 2:
                raise ValueError(f"FILL block truncated at src={src+1:#x}")
            length = packed[src] * 0x100 + packed[src - 1]; src -= 2
            fill   = packed[src]; src -= 1
            if dst - length + 1 < 0:
                raise ValueError(f"FILL block overflows output buffer (dst={dst}, length={length})")
            for _ in range(length):
                out[dst] = fill; dst -= 1
        elif op == 0xB2:
            if src < 2:
                raise ValueError(f"COPY block truncated at src={src+1:#x}")
            length = packed[src] * 0x100 + packed[src - 1]; src -= 2
            if dst - length + 1 < 0:
                raise ValueError(f"COPY block overflows output buffer (dst={dst}, length={length})")
            if src - length + 1 < 0:
                raise ValueError(f"COPY block reads past start of packed data (src={src}, length={length})")
            for _ in range(length):
                out[dst] = packed[src]; dst -= 1; src -= 1
        else:
            raise ValueError(f"Unknown EXEPACK command {cmd:#04x} at packed[{src+1:#x}]")

        if is_last:
            break

    return out, dst

def decode_reloc_table(reloc_data):
    entries, pos = [], 0
    for section in range(16):
        if pos + 2 > len(reloc_data):
            break
        count = struct.unpack_from("<H", reloc_data, pos)[0]; pos += 2
        count = min(count, (len(reloc_data) - pos) // 2)
        for _ in range(count):
            offset = struct.unpack_from("<H", reloc_data, pos)[0]; pos += 2
            entries.append((0x1000 * section, offset))
    return entries

def build_mz_exe(unpacked_image, reloc_entries, real_CS, real_IP, real_SS, real_SP, min_alloc, max_alloc):
    reloc_count = len(reloc_entries)
    header_para = ((0x1C + reloc_count * 4) + 15) // 16
    header_size = header_para * 16
    total_size  = header_size + len(unpacked_image)

    out = bytearray(total_size)
    out[0:2] = b'MZ'
    for off, val in [
        (0x02, total_size % 512), (0x04, (total_size + 511) // 512),
        (0x06, reloc_count),      (0x08, header_para),
        (0x0A, min_alloc),        (0x0C, max_alloc),
        (0x0E, real_SS),          (0x10, real_SP),
        (0x12, 0),                (0x14, real_IP),
        (0x16, real_CS),          (0x18, 0x1C),
        (0x1A, 0),
    ]:
        write_u16(out, off, val)

    rpos = 0x1C
    for seg, off in reloc_entries:
        write_u16(out, rpos, off); rpos += 2
        write_u16(out, rpos, seg); rpos += 2

    out[header_size:header_size + len(unpacked_image)] = unpacked_image
    return out

def unpack_in_memory(data: bytearray) -> bytearray:
    if data[0:2] != b'MZ':
        return data
    try:
        vars_start, sig_offset = find_exepack_vars(data)
    except ValueError:
        return data
    try:
        real_IP      = read_u16(data, vars_start + 0x00)
        real_CS      = read_u16(data, vars_start + 0x02)
        exepack_size = read_u16(data, vars_start + 0x06)
        real_SP      = read_u16(data, vars_start + 0x08)
        real_SS      = read_u16(data, vars_start + 0x0A)
        dest_len     = read_u16(data, vars_start + 0x0C)
        min_alloc    = read_u16(data, 0x0A)
        max_alloc    = read_u16(data, 0x0C)

        ERROR_STRING    = b'Packed file is corrupt'
        stub_code_start = vars_start + sig_offset + 2
        err_pos = data.find(ERROR_STRING, stub_code_start, min(stub_code_start + 0x200, len(data)))

        if err_pos == -1:
            reloc_start = vars_start + (sig_offset + 2) + 0x105 + 0x16
        else:
            reloc_start = err_pos + len(ERROR_STRING)

        reloc_end  = vars_start + exepack_size
        if reloc_end > len(data) or reloc_end <= reloc_start:
            reloc_end = len(data)
        reloc_data = data[reloc_start:reloc_end]

        packed        = data[read_u16(data, 0x08) * 16:vars_start]
        unpacked_size = dest_len * 16

        decompressed_top, dst_stop = decompress_exepack(packed, unpacked_size)

        unpacked_image = bytearray(unpacked_size)
        prefix_end = dst_stop + 1
        unpacked_image[:prefix_end] = packed[:prefix_end]
        unpacked_image[prefix_end:] = decompressed_top[prefix_end:]

        reloc_entries = [(s, o) for s, o in decode_reloc_table(reloc_data) if s or o]

        result = build_mz_exe(unpacked_image, reloc_entries, real_CS, real_IP, real_SS, real_SP, min_alloc, max_alloc)
        if len(result) <= len(data):
            return data
        get_mz_relocation_sites(result)
        return result
    except Exception:
        return data


def get_mz_relocation_sites(data) -> list[int]:
    if len(data) < 0x1C or data[0:2] != b'MZ':
        raise ValueError("MZ header not found")

    reloc_count = read_u16(data, 0x06)
    header_size = read_u16(data, 0x08) * 16
    reloc_start = read_u16(data, 0x18)
    reloc_end = reloc_start + reloc_count * 4

    if header_size < 0x1C or header_size > len(data):
        raise ValueError("Invalid MZ header size")
    if reloc_start < 0x1C or reloc_end > header_size or reloc_end > len(data):
        raise ValueError("Invalid MZ relocation table")

    sites = set()
    for pos in range(reloc_start, reloc_end, 4):
        offset, segment = struct.unpack_from("<HH", data, pos)
        site = header_size + segment * 16 + offset
        if site < header_size or site + 2 > len(data):
            raise ValueError(f"MZ relocation site outside image: {site:#x}")
        sites.add(site)
    return sorted(sites)


def _canonical_mz_relocation_topology(data):
    if len(data) < 0x1C or bytes(data[:2]) != b"MZ":
        raise ValueError("Not a complete MZ image")
    header_size = int.from_bytes(data[0x08:0x0A], "little") * 16
    relocation_count = int.from_bytes(data[0x06:0x08], "little")
    relocation_offset = int.from_bytes(data[0x18:0x1A], "little")
    relocation_end = relocation_offset + relocation_count * 4
    if (
        header_size < 0x1C
        or header_size > len(data)
        or relocation_offset < 0x1C
        or relocation_end > header_size
    ):
        raise ValueError("Invalid MZ relocation table layout")

    pairs = []
    for pos in range(relocation_offset, relocation_end, 4):
        offset = int.from_bytes(data[pos:pos + 2], "little")
        segment = int.from_bytes(data[pos + 2:pos + 4], "little")
        site = header_size + segment * 16 + offset
        if site < header_size or site + 2 > len(data):
            raise ValueError("MZ relocation source outside image")
        pairs.append((segment, offset))

    canonical = b"".join(
        segment.to_bytes(2, "little") + offset.to_bytes(2, "little")
        for segment, offset in sorted(pairs)
    )
    return {
        "header_size": header_size,
        "relocation_count": relocation_count,
        "relocation_offset": relocation_offset,
        "sha256": hashlib.sha256(canonical).hexdigest().upper(),
    }


def _match_immutable_code_anchor(data, header_size, anchor):
    image_offset, pattern_text = anchor
    tokens = pattern_text.split()
    wildcard_offsets = tuple(i for i, token in enumerate(tokens) if token == "??")
    if wildcard_offsets != (9, 10):
        return False
    try:
        expected = tuple(None if token == "??" else int(token, 16) for token in tokens)
    except ValueError:
        return False
    if any(value is not None and not 0 <= value <= 0xFF for value in expected):
        return False
    start = header_size + image_offset
    end = start + len(expected)
    if start < header_size or end > len(data):
        return False
    return all(value is None or data[start + index] == value for index, value in enumerate(expected))


def _matches_immutable_profile(data, profile_name, profile, verbose=False, collect=False):
    lines = []
    def emit(msg):
        if collect:
            lines.append(msg)
        elif verbose:
            print(msg)
    pname = profile_name
    signature = profile.get("immutable_signature")
    if not signature:
        emit(f"[detect:{pname}] FAIL: no immutable_signature")
        return (False, lines) if collect else False
    anchors = signature.get("code_anchors", ())
    if len(anchors) != 3:
        emit(f"[detect:{pname}] FAIL: expected 3 anchors, got {len(anchors)}")
        return (False, lines) if collect else False
    try:
        topology = _canonical_mz_relocation_topology(data)
    except (TypeError, ValueError) as exc:
        emit(f"[detect:{pname}] FAIL: _canonical_mz_relocation_topology raised {exc}")
        return (False, lines) if collect else False
    expected_sha = signature["relocation_topology_sha256"]
    sha_ok = (topology["sha256"] == expected_sha) if isinstance(expected_sha, str) \
             else (topology["sha256"] in expected_sha)
    checks = [
        ("header_size",       topology["header_size"],       signature["header_size"]),
        ("relocation_offset", topology["relocation_offset"], signature["relocation_table_offset"]),
        ("relocation_count",  topology["relocation_count"],  signature["relocation_count"]),
        ("reloc_sha256",      sha_ok,                        True),
        ("entry_cs (0x16)",   int.from_bytes(data[0x16:0x18], "little"), signature["entry_cs"]),
        ("entry_ip (0x14)",   int.from_bytes(data[0x14:0x16], "little"), signature["entry_ip"]),
    ]
    failed = False
    for name, got, expected in checks:
        if name == "relocation_count" and isinstance(expected, (list, tuple, set)):
            ok = got in expected
        else:
            ok = got == expected
    
        if name == "reloc_sha256":
            if ok:
                status = f"ok  ({topology['sha256']})"
            else:
                expected_list = [expected_sha] if isinstance(expected_sha, str) else list(expected_sha)
                status = f"FAIL  got={topology['sha256']}  expected={expected_list}"
        else:
            got_s = got if isinstance(got, str) else hex(got)
    
            if isinstance(expected, str):
                expected_s = expected
            elif isinstance(expected, (list, tuple, set)):
                expected_s = "[" + ", ".join(hex(v) if isinstance(v, int) else str(v) for v in expected) + "]"
            else:
                expected_s = hex(expected)
    
            status = "ok" if ok else f"FAIL  got={got_s}  expected={expected_s}"
    
        emit(f"[detect:{pname}]   {name}: {status}")
        if not ok:
            failed = True
    if failed:
        return (False, lines) if collect else False
    for i, anchor in enumerate(anchors):
        ok = _match_immutable_code_anchor(data, topology["header_size"], anchor)
        img_off  = anchor[0]
        file_off = topology["header_size"] + img_off
        status   = "ok" if ok else f"FAIL  file_offset={hex(file_off)}  img_offset={hex(img_off)}"
        emit(f"[detect:{pname}]   anchor[{i}] @ img {hex(img_off)}: {status}")
        if not ok:
            return (False, lines) if collect else False
    emit(f"[detect:{pname}] MATCH")
    return (True, lines) if collect else True


def detect_game_profile(data, profiles):
    header = f"[detect_profile] file size={hex(len(data))}, MZ={bytes(data[:2]) if len(data) >= 2 else '?'}"
    all_logs = [header]
    matches = []
    for name, profile in profiles.items():
        all_logs.append(f"[detect_profile] --- testing profile: {name} ---")
        matched, lines = _matches_immutable_profile(data, name, profile, collect=True)
        all_logs.extend(lines)
        if matched:
            matches.append(name)
    result = matches[0] if len(matches) == 1 else None
    if result is not None:
        print(f"[detect_profile] detected={result}")
    else:
        for line in all_logs:
            print(line)
        print(f"[detect_profile] result=None  (all matches={matches})")
    return result


# ------------------------------------------------------------------ LE (DOS/4GW) ----
class LEFixup:
    """One source location of an LE fixup record (a record with a source list yields several)."""
    __slots__ = ("src_file", "src_lin", "kind", "flags", "tobj", "toff", "additive",
                 "obj_pos", "obj_size", "off_pos", "off_size")

    def __init__(self, **kw):
        for name in self.__slots__:
            setattr(self, name, kw.get(name))


class LEImage:
    PAGE_FILE_FLAGS_OK = 0

    def __init__(self, data):
        if len(data) < 0x40 or bytes(data[:2]) not in (b"MZ", b"ZM"):
            raise ValueError("not an MZ container")
        le = struct.unpack_from("<I", data, 0x3C)[0]
        if le + 0xB0 > len(data) or bytes(data[le:le + 2]) != b"LE":
            raise ValueError("LE header not found")
        self.le = le
        u = lambda o: struct.unpack_from("<I", data, le + o)[0]
        self.page_size = u(0x28)
        self.num_pages = u(0x14)
        self.data_pages = u(0x80)
        num_obj = u(0x44)
        obj_tbl, pmap, fpt, frt = le + u(0x40), le + u(0x48), le + u(0x68), le + u(0x6C)
        if self.page_size != 0x1000 or not 0 < num_obj <= 64 or not 0 < self.num_pages < 0x10000:
            raise ValueError("unexpected LE geometry")
        self.objects = []
        for i in range(num_obj):
            vsize, base, flags, first, count, _ = struct.unpack_from("<6I", data, obj_tbl + i * 24)
            self.objects.append({"vsize": vsize, "base": base, "flags": flags, "first": first, "count": count})
        for i in range(self.num_pages):                      # pages must be stored sequentially
            hi, lo, fl = struct.unpack_from("<HBB", data, pmap + i * 4)
            if ((hi << 8) | lo) != i + 1 or fl != 0:
                raise ValueError("non-sequential / non-plain LE page map")
        end_pages = self.data_pages + (self.num_pages - 1) * self.page_size
        if end_pages > len(data):
            raise ValueError("LE data pages outside file")
        self._fixup_offsets = [struct.unpack_from("<I", data, fpt + i * 4)[0] for i in range(self.num_pages + 1)]
        self._frt = frt
        self.fixups = self._parse_fixups(data)

    # --- geometry
    def page_file_offset(self, page):                        # page is 1-based
        return self.data_pages + (page - 1) * self.page_size

    def object_file_offset(self, obj):                       # obj is 1-based
        return self.page_file_offset(self.objects[obj - 1]["first"])

    def file_to_object(self, file_off):
        """file offset -> (object number, offset in object) or None."""
        for number, o in enumerate(self.objects, 1):
            start = self.page_file_offset(o["first"])
            if start <= file_off < start + o["count"] * self.page_size:
                return number, file_off - start
        return None

    def object_to_file(self, obj, off):
        o = self.objects[obj - 1]
        if off >= o["count"] * self.page_size:
            raise ValueError("offset beyond the stored pages of object %d" % obj)
        return self.object_file_offset(obj) + off

    def _page_object(self, page):
        for number, o in enumerate(self.objects, 1):
            if o["first"] <= page < o["first"] + o["count"]:
                return o["base"] + (page - o["first"]) * self.page_size
        raise ValueError("page %d belongs to no object" % page)

    # --- fixups
    def _parse_fixups(self, data):
        out = []
        for page in range(1, self.num_pages + 1):
            pbase = self._page_object(page)
            pos = self._frt + self._fixup_offsets[page - 1]
            stop = self._frt + self._fixup_offsets[page]
            while pos < stop:
                stype, flags = data[pos], data[pos + 1]
                pos += 2
                if stype & 0x20:
                    count = data[pos]; pos += 1
                    srcs = list(struct.unpack_from("<%dh" % count, data, pos)); pos += 2 * count
                else:
                    srcs = [struct.unpack_from("<h", data, pos)[0]]; pos += 2
                if flags & 3:
                    raise ValueError("only internal-reference fixups are supported")
                obj_pos, obj_size = pos, (2 if flags & 0x40 else 1)
                tobj = int.from_bytes(data[pos:pos + obj_size], "little"); pos += obj_size
                kind = stype & 0xF
                toff = off_pos = off_size = None
                if kind != 2:
                    off_pos, off_size = pos, (4 if flags & 0x10 else 2)
                    toff = int.from_bytes(data[pos:pos + off_size], "little"); pos += off_size
                additive = 0
                if flags & 0x04:
                    size = 4 if flags & 0x20 else 2
                    additive = int.from_bytes(data[pos:pos + size], "little"); pos += size
                for s in srcs:
                    out.append(LEFixup(src_file=self.page_file_offset(page) + s, src_lin=pbase + s,
                                       kind=kind, flags=flags, tobj=tobj, toff=toff, additive=additive,
                                       obj_pos=obj_pos, obj_size=obj_size, off_pos=off_pos, off_size=off_size))
            if pos != stop:
                raise ValueError("LE fixup parsing desynchronised on page %d" % page)
        return out

    def sources_sha256(self):
        h = hashlib.sha256()
        for f in sorted(self.fixups, key=lambda f: (f.src_lin, f.kind)):
            h.update(struct.pack("<IB", f.src_lin & 0xFFFFFFFF, f.kind))
        return h.hexdigest().upper()


def parse_le_image(data) -> LEImage:
    return LEImage(data)


class FlatImage:
    """Flat 32-bit image with no relocation tables (FLTD.EXE).  Mimics the part of LEImage that
    BMHExeStrings needs: the pointer slots listed in the profile act as 'fixups' whose target is the
    u32 stored in the slot (object 1, offset = file offset - image_file_base)."""

    def __init__(self, data, profile):
        self.base = profile["image_file_base"]
        if len(data) <= self.base:
            raise ValueError("file too small for the flat image")
        self.page_size = 1
        self.objects = [{"base": 0, "vsize": len(data) - self.base, "flags": 0, "first": 1,
                         "count": len(data) - self.base}]
        self.fixups = []
        for slot in profile["pointer_slots"]:
            value = struct.unpack_from("<I", data, slot)[0]
            self.fixups.append(LEFixup(src_file=slot, src_lin=slot - self.base, kind=7, flags=0, tobj=1,
                                       toff=value, additive=0, obj_pos=None, obj_size=0,
                                       off_pos=slot, off_size=4))

    def scan_references(self, data, ranges):
        """File offsets inside the string ranges that ANY 32-bit value of the image could point at
        (also values that are not listed slots: pointers to other strings, empty strings, tables)."""
        refs = set()
        top = max(b for _, b in ranges) - self.base
        lo_hi = (top >> 16) & 0xFFFF
        pattern = re.compile(b"(?=(..)" + re.escape(struct.pack("<H", lo_hi)) + b")", re.S)
        for m in pattern.finditer(bytes(data), self.base):
            target = self.base + (struct.unpack("<H", m.group(1))[0] | (lo_hi << 16))
            if any(a <= target <= b for a, b in ranges):
                refs.add(target)
        return refs

    def object_file_offset(self, obj):
        return self.base

    def object_to_file(self, obj, off):
        if not 0 <= off < self.objects[0]["count"]:
            raise ValueError("offset beyond the image")
        return self.base + off

    def file_to_object(self, file_off):
        if self.base <= file_off < self.base + self.objects[0]["count"]:
            return 1, file_off - self.base
        return None


def open_bmh_image(data, profile):
    return FlatImage(data, profile) if profile.get("format", "le") == "flat" else LEImage(data)


def _bmh_cave_is_clean(data, image, cave):
    """True when every byte of the cave is 0x00 or inside a NUL-terminated string a fixup points at
    (a translated EXE keeps relocated strings there)."""
    lo = image.object_to_file(cave["object"], cave["start"])
    hi = image.object_to_file(cave["object"], cave["end"] - 1) + 1
    covered = bytearray(hi - lo)
    for f in image.fixups:
        if f.tobj == cave["object"] and f.toff is not None and cave["start"] <= f.toff < cave["end"]:
            a = lo + f.toff - cave["start"]
            z = bytes(data).find(b"\x00", a, hi)
            if z < 0:
                return False
            covered[a - lo:z - lo + 1] = b"\x01" * (z - a + 1)
    return not any(b and not covered[i] for i, b in enumerate(data[lo:hi]))


def _anchors_match(data, prof):
    return all(bytes(data[off:off + len(pattern)]) == pattern for off, pattern in prof["anchors"])


def _detect_le(data, prof):
    if struct.unpack_from("<I", data, 0x3C)[0] != prof["le_offset"]:
        return False
    image = LEImage(data)
    got = tuple((o["base"], o["vsize"], o["flags"], o["first"], o["count"]) for o in image.objects)
    if got != tuple(prof["objects"]) or len(image.fixups) != prof["fixup_count"]:
        return False
    if image.sources_sha256() != prof["fixup_sources_sha256"]:
        return False
    return _bmh_cave_is_clean(data, image, prof["cave"])


def _detect_flat(data, prof):
    if len(data) != prof["file_size"] or bytes(data[:2]) != b"MZ":
        return False
    base = prof["image_file_base"]
    code_lo, code_hi = prof["code_range"]
    code = bytearray(data[code_lo:code_hi])
    ranges = prof["string_ranges"]
    for slot in prof["pointer_slots"]:
        target = base + struct.unpack_from("<I", data, slot)[0]          # every slot must still hit a string
        if not any(a <= target <= b for a, b in ranges) or bytes(data).find(b"\x00", target) < 0:
            return False
        if code_lo <= slot < code_hi:
            code[slot - code_lo:slot - code_lo + 4] = bytes(4)
    return hashlib.sha256(bytes(code)).hexdigest().upper() == prof["code_sha256"]


def detect_bmh_exe_profile(data, profiles=None):
    """Name of the BMH_EXE_PROFILES entry matching this executable, else None (never raises).
    The checks only look at structure and non-translatable data, so an already translated EXE is
    still recognised."""
    profiles = BMH_EXE_PROFILES if profiles is None else profiles
    for name, prof in profiles.items():
        try:
            if len(data) < 0x40 or not _anchors_match(data, prof):
                continue
            ok = _detect_flat(data, prof) if prof.get("format", "le") == "flat" else _detect_le(data, prof)
            if ok:
                return name
        except (ValueError, struct.error, IndexError, KeyError):
            continue
    return None


__all__ = [
    'unpack_in_memory',
    'get_mz_relocation_sites',
    'detect_game_profile',
    'GAME_PROFILES',
    'EXE_FONT_PROFILES',
    'BMH_EXE_PROFILES',
    'LEImage',
    'parse_le_image',
    'FlatImage',
    'open_bmh_image',
    'detect_bmh_exe_profile',
]
