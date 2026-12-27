from __future__ import annotations
import tkinter as tk
from tkinter import ttk
from charmap import CharmapEncodeError, charmap_decode, charmap_encode
from exe_handler import EXE_FONT_PROFILES
from vga_editor import _PAL_NORMAL20

class _YearMixin:

    _YEAR_MIN = 1900
    _YEAR_MAX = 2099

    def _year_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("code_year")
        if not isinstance(offset, int) or offset < 0 or offset + 2 > len(self.exe_data):
            return None
        return offset

    def _sync_year_widget(self):
        if not hasattr(self, "year_spinbox"):
            return
        if self._year_offset() is not None:
            if not self.year_container.winfo_manager():
                self.year_container.pack(fill=tk.X, pady=6)
            self.year_spinbox.config(state=tk.NORMAL)
            return
        self.year_spinbox.config(state=tk.DISABLED)
        self.year_container.pack_forget()
        self.year_var.set("")
        self._last_valid_year = None

    def _revert_year(self):
        self.year_var.set("" if self._last_valid_year is None else str(self._last_valid_year))

    def _read_year_from_exe(self):
        offset = self._year_offset()
        if offset is None:
            self._last_valid_year = None
            self.year_var.set("")
        else:
            self._last_valid_year = int.from_bytes(self.exe_data[offset:offset + 2], "little")
            self.year_var.set(str(self._last_valid_year))
        self._sync_year_widget()

    def _commit_year(self, event=None):
        offset = self._year_offset()
        if offset is None:
            return
        raw = self.year_var.get().strip()
        if not raw.isdigit():
            self._revert_year()
            return
        value = int(raw)
        if not (self._YEAR_MIN <= value <= self._YEAR_MAX):
            self._revert_year()
            return
        writes = [(offset, value)]
        for profile_key, delta in (("code_year+1", 1), ("code_year+3", 3)):
            year_offsets = self.profile.get(profile_key, ())
            if not isinstance(year_offsets, (tuple, list)):
                self._revert_year()
                return
            for year_offset in year_offsets:
                if (
                    not isinstance(year_offset, int)
                    or year_offset < 0
                    or year_offset + 2 > len(self.exe_data)
                ):
                    self._revert_year()
                    return
                writes.append((year_offset, value + delta))
        max_config = self.profile.get("code_year_max")
        if max_config is not None:
            if (
                not isinstance(max_config, (tuple, list))
                or len(max_config) != 2
                or not isinstance(max_config[0], (tuple, list))
                or not isinstance(max_config[1], int)
                or not 0 <= max_config[1] <= 0xFFFF
            ):
                self._revert_year()
                return
            max_offsets, max_value = max_config
            for max_offset in max_offsets:
                if (
                    not isinstance(max_offset, int)
                    or max_offset < 0
                    or max_offset + 2 > len(self.exe_data)
                ):
                    self._revert_year()
                    return
                writes.append((max_offset, max_value))
        relative_offsets = self.profile.get("code_year-1963", ())
        if not isinstance(relative_offsets, (tuple, list)):
            self._revert_year()
            return
        for relative_offset in relative_offsets:
            if (
                not isinstance(relative_offset, int)
                or isinstance(relative_offset, bool)
                or relative_offset < 0
                or relative_offset >= len(self.exe_data)
            ):
                self._revert_year()
                return
        changed = False
        for write_offset, write_value in writes:
            try:
                payload = write_value.to_bytes(2, "little", signed=True)
            except OverflowError:
                self._revert_year()
                return
            if bytes(self.exe_data[write_offset:write_offset + 2]) != payload:
                self.exe_data[write_offset:write_offset + 2] = payload
                changed = True
        relative_byte = (value - 1963) & 0xFF
        for relative_offset in relative_offsets:
            if self.exe_data[relative_offset] != relative_byte:
                self.exe_data[relative_offset] = relative_byte
                changed = True
        self.year_var.set(str(value))
        self._last_valid_year = value
        if changed:
            self._invalidate_diff_preview("year-change")
            self._update_save_state()


class _MoneyMixin:
    """Starting money (two values) stored as 32-bit immediates split in two 16-bit words.

    profile["start_money"] = (offset_a, offset_b)
        offset_a -> levels 0, 2-5   (low word at offset, high word at offset + _MONEY_HIGH_DELTA)
        offset_b -> level 1         (same layout)
    """

    _MONEY_MIN = 0
    _MONEY_MAX = 99_999_999
    _MONEY_STEP = 100_000
    _MONEY_HIGH_DELTA = 7

    def _money_offsets(self):
        if not self._supported_loaded():
            return None
        config = self.profile.get("start_money")
        if not isinstance(config, (tuple, list)) or len(config) != 2:
            return None
        for offset in config:
            if (
                not isinstance(offset, int)
                or isinstance(offset, bool)
                or offset < 0
                or offset + self._MONEY_HIGH_DELTA + 2 > len(self.exe_data)
            ):
                return None
        return tuple(config)

    def _money_range(self, offset):
        return offset, self._MONEY_HIGH_DELTA + 2

    def _money_changed(self):
        offsets = self._money_offsets()
        if offsets is None:
            return False
        return any(self._range_changed(*self._money_range(off)) for off in offsets)

    def _money_value_at(self, offset):
        low = int.from_bytes(self.exe_data[offset:offset + 2], "little")
        high_offset = offset + self._MONEY_HIGH_DELTA
        high = int.from_bytes(self.exe_data[high_offset:high_offset + 2], "little")
        return (high << 16) | low

    def _money_vars(self):
        return (self.money_a_var, self.money_b_var)

    def _sync_money_widget(self):
        if not hasattr(self, "money_a_spinbox"):
            return
        if self._money_offsets() is not None:
            if not self.money_container.winfo_manager():
                self.money_container.pack(fill=tk.X, pady=6)
            self.money_a_spinbox.config(state=tk.NORMAL)
            self.money_b_spinbox.config(state=tk.NORMAL)
            return
        self.money_a_spinbox.config(state=tk.DISABLED)
        self.money_b_spinbox.config(state=tk.DISABLED)
        self.money_container.pack_forget()
        self.money_a_var.set("")
        self.money_b_var.set("")
        self._last_valid_money = [None, None]

    def _revert_money(self, index=None):
        indexes = (0, 1) if index is None else (index,)
        for i in indexes:
            last = self._last_valid_money[i]
            self._money_vars()[i].set("" if last is None else str(last))

    def _read_money_from_exe(self):
        offsets = self._money_offsets()
        if offsets is None:
            self._last_valid_money = [None, None]
            self.money_a_var.set("")
            self.money_b_var.set("")
        else:
            self._last_valid_money = [self._money_value_at(off) for off in offsets]
            for var, value in zip(self._money_vars(), self._last_valid_money):
                var.set(str(value))
        self._sync_money_widget()

    @staticmethod
    def _parse_money(raw):
        cleaned = raw.strip().replace(".", "").replace(",", "").replace(" ", "").replace("'", "")
        return int(cleaned) if cleaned.isdigit() else None

    def _commit_money(self, index, event=None):
        offsets = self._money_offsets()
        if offsets is None:
            return
        value = self._parse_money(self._money_vars()[index].get())
        if value is None or not (self._MONEY_MIN <= value <= self._MONEY_MAX):
            self._revert_money(index)
            return
        offset = offsets[index]
        high_offset = offset + self._MONEY_HIGH_DELTA
        low_payload = (value & 0xFFFF).to_bytes(2, "little")
        high_payload = ((value >> 16) & 0xFFFF).to_bytes(2, "little")
        changed = False
        for write_offset, payload in ((offset, low_payload), (high_offset, high_payload)):
            if bytes(self.exe_data[write_offset:write_offset + 2]) != payload:
                self.exe_data[write_offset:write_offset + 2] = payload
                changed = True
        self._money_vars()[index].set(str(value))
        self._last_valid_money[index] = value
        if changed:
            self._invalidate_diff_preview("money-change")
            self._update_save_state()

    def _commit_money_a(self, event=None):
        self._commit_money(0, event)

    def _commit_money_b(self, event=None):
        self._commit_money(1, event)


class _RegionMixin:

    _REGION_VARIANTS = (
        ("region.1", 1),
        ("region.2", 2),
        ("region.3", 3),
        ("region.4", 4),
    )

    def _region_index(self, value):
        for index, (_key, variant) in enumerate(self._REGION_VARIANTS):
            if value == variant:
                return index
        return None

    def _region_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("region_offset")
        if not isinstance(offset, int) or offset < 0 or offset + 8 > len(self.exe_data):
            return None
        if int.from_bytes(self.exe_data[offset + 2:offset + 4], "little") != 0:
            return None
        if int.from_bytes(self.exe_data[offset + 6:offset + 8], "little") != 0:
            return None
        return offset

    def _region_values(self):
        return [self.tr(key) for key, _variant in self._REGION_VARIANTS]

    def _sync_region_widget(self):
        if not hasattr(self, "region_a_combo"):
            return
        if self._region_offset() is not None:
            values = self._region_values()
            if not self.region_container.winfo_manager():
                self.region_container.pack(fill=tk.X, pady=6)
            for combo in (self.region_a_combo, self.region_b_combo):
                combo.config(values=values, state="readonly")
            return
        for combo in (self.region_a_combo, self.region_b_combo):
            combo.config(state=tk.DISABLED)
        self.region_container.pack_forget()
        self.region_a_var.set("")
        self.region_b_var.set("")
        self._last_valid_region_a = None
        self._last_valid_region_b = None

    def _revert_region(self, combo, var, last_value):
        if last_value is None:
            var.set("")
        else:
            combo.current(last_value)

    def _read_region_from_exe(self):
        offset = self._region_offset()
        values = (None, None)
        if offset is not None:
            values = (
                int.from_bytes(self.exe_data[offset:offset + 4], "little"),
                int.from_bytes(self.exe_data[offset + 4:offset + 8], "little"),
            )

        indices = tuple(
            self._region_index(value) if value is not None else None
            for value in values
        )

        combo_specs = (
            (self.region_a_combo, self.region_a_var, "_last_valid_region_a", indices[0]),
            (self.region_b_combo, self.region_b_var, "_last_valid_region_b", indices[1]),
        )
        label_values = self._region_values()
        for combo, var, last_attr, index in combo_specs:
            combo.config(values=label_values)
            if index is None:
                var.set("")
                setattr(self, last_attr, None)
            else:
                combo.current(index)
                setattr(self, last_attr, index)

        self._sync_region_widget()

    def _commit_region(self, combo, var, last_attr, field_offset, event=None):
        offset = self._region_offset()
        if offset is None:
            return

        index = combo.current()
        if not 0 <= index < len(self._REGION_VARIANTS):
            self._revert_region(combo, var, getattr(self, last_attr))
            return

        value = self._REGION_VARIANTS[index][1]
        payload = value.to_bytes(4, "little")
        file_offset = offset + field_offset

        if bytes(self.exe_data[file_offset:file_offset + 4]) == payload:
            setattr(self, last_attr, index)
            return

        self.exe_data[file_offset:file_offset + 4] = payload
        setattr(self, last_attr, index)
        self._invalidate_diff_preview("region-change")
        self._update_save_state()

    def _commit_region_a(self, event=None):
        self._commit_region(
            self.region_a_combo, self.region_a_var,
            "_last_valid_region_a", 0, event,
        )

    def _commit_region_b(self, event=None):
        self._commit_region(
            self.region_b_combo, self.region_b_var,
            "_last_valid_region_b", 4, event,
        )


class _PointsMixin:

    def _points_rule_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("points_offset")
        if not isinstance(offset, int):
            return None
        if offset < 0 or offset + 2 > len(self.exe_data):
            return None
        val = int.from_bytes(self.exe_data[offset:offset + 2], "little")
        if val not in (2, 3):
            return None
        return offset

    def _sync_points_widget(self):
        if not hasattr(self, "points_combo"):
            return
        if self._points_rule_offset() is not None:
            if not self.points_container.winfo_manager():
                self.points_container.pack(fill=tk.X, pady=6)
            self.points_combo.config(state="readonly")
            return
        self.points_combo.config(state=tk.DISABLED)
        self.points_container.pack_forget()
        self.points_var.set("")
        self._last_valid_points = None

    def _revert_points(self):
        self.points_var.set("" if self._last_valid_points is None else str(self._last_valid_points))

    def _read_points_from_exe(self):
        offset = self._points_rule_offset()
        if offset is None:
            self._last_valid_points = None
            self.points_var.set("")
        else:
            self._last_valid_points = int.from_bytes(self.exe_data[offset:offset + 2], "little")
            self.points_var.set(str(self._last_valid_points))
        self._sync_points_widget()

    def _commit_points(self, event=None):
        offset = self._points_rule_offset()
        if offset is None:
            return
        raw = self.points_var.get().strip()
        if not raw.isdigit():
            self._revert_points()
            return
        value = int(raw)
        if value not in (2, 3):
            self._revert_points()
            return
        self.points_var.set(str(value))
        self._last_valid_points = value
        payload = value.to_bytes(2, "little")
        if bytes(self.exe_data[offset:offset + 2]) == payload:
            return
        self.exe_data[offset:offset + 2] = payload
        self._invalidate_diff_preview("points-change")
        self._update_save_state()


class _TrainingCharsMixin:

    # Fixed, in-place field: never relocated, never longer than this.
    _TRAINING_CHARS_LEN = 5

    def _training_chars_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("training_chars")
        size = self._TRAINING_CHARS_LEN
        if not isinstance(offset, int) or offset < 0 or offset + size > len(self.exe_data):
            return None
        if not all(0x20 <= b <= 0x7E for b in self.exe_data[offset:offset + size]):
            return None
        return offset

    def _training_chars_input_ok(self, proposed):
        # Tk key/paste validator: printable ASCII, at most 5 characters.
        return len(proposed) <= self._TRAINING_CHARS_LEN and all(" " <= c <= "~" for c in proposed)

    def _sync_training_chars_widget(self):
        if not hasattr(self, "training_chars_entry"):
            return
        if self._training_chars_offset() is not None:
            if not self.training_chars_container.winfo_manager():
                kwargs = {"fill": tk.X, "pady": 6}
                if self.flag_container.winfo_manager():
                    kwargs["before"] = self.flag_container
                self.training_chars_container.pack(**kwargs)
            self.training_chars_entry.config(state=tk.NORMAL)
            return
        self.training_chars_entry.config(state=tk.DISABLED)
        self.training_chars_container.pack_forget()
        self.training_chars_var.set("")
        self._last_valid_training_chars = None

    def _read_training_chars_from_exe(self):
        offset = self._training_chars_offset()
        if offset is None:
            self._last_valid_training_chars = None
        else:
            raw = bytes(self.exe_data[offset:offset + self._TRAINING_CHARS_LEN])
            self._last_valid_training_chars = raw.decode("ascii")
        self.training_chars_var.set(self._last_valid_training_chars or "")
        self._sync_training_chars_widget()

    def _commit_training_chars(self, event=None):
        offset = self._training_chars_offset()
        if offset is None:
            return
        text = self.training_chars_var.get()
        size = self._TRAINING_CHARS_LEN
        if len(text) != size or not self._training_chars_input_ok(text):
            self.training_chars_var.set(self._last_valid_training_chars or "")
            return
        self._last_valid_training_chars = text
        payload = text.encode("ascii")
        if bytes(self.exe_data[offset:offset + size]) == payload:
            return
        self.exe_data[offset:offset + size] = payload
        self._invalidate_diff_preview("training-chars-change")
        self._update_save_state()


class _WdlMixin:

    def _wdl_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("wdl_map")
        if not isinstance(offset, int) or offset < 0 or offset + 6 > len(self.exe_data):
            return None
        return offset

    def _sync_wdl_widget(self):
        if not hasattr(self, "wdl_container"):
            return
        if self._wdl_offset() is not None:
            for i in range(6):
                combo = getattr(self, f"_wdl_combo_{i}", None)
                if combo:
                    combo.config(state="readonly")
            return
        for i in range(6):
            combo = getattr(self, f"_wdl_combo_{i}", None)
            if combo:
                combo.config(state=tk.DISABLED)
            v = getattr(self, f"_wdl_var_{i}", None)
            if v:
                v.set("")
        self._wdl_last_valid = [None] * 6

    def _wdl_char_from_byte(self, value):
        try:
            return bytes((value,)).decode("cp437")
        except (ValueError, UnicodeDecodeError):
            return ""

    def _wdl_byte_from_char(self, value):
        if not value:
            raise ValueError
        encoded = value[0].encode("cp437")
        if len(encoded) != 1:
            raise ValueError
        return encoded[0]

    def _read_wdl_from_exe(self):
        offset = self._wdl_offset()
        if offset is None:
            self._wdl_last_valid = [None] * 6
            for i in range(6):
                v = getattr(self, f"_wdl_var_{i}", None)
                if v:
                    v.set("")
        else:
            for i in range(6):
                byte_val = self.exe_data[offset + i]
                self._wdl_last_valid[i] = byte_val
                v = getattr(self, f"_wdl_var_{i}", None)
                char_value = self._wdl_char_from_byte(byte_val)
                if v:
                    v.set(char_value if char_value in self._wdl_char_values else "")
        self._sync_wdl_widget()

    def _commit_wdl(self, box_index: int, event=None):
        offset = self._wdl_offset()
        if offset is None:
            return
        v = getattr(self, f"_wdl_var_{box_index}", None)
        if v is None:
            return
        raw = v.get()
        try:
            value = self._wdl_byte_from_char(raw)
            if not 0 <= value <= 0xFF:
                raise ValueError
        except (ValueError, UnicodeEncodeError):
            prev = self._wdl_last_valid[box_index]
            v.set(self._wdl_char_from_byte(prev) if prev is not None else "")
            return
        self._wdl_last_valid[box_index] = value
        file_offset = offset + box_index
        if self.exe_data[file_offset] == value:
            return
        self.exe_data[file_offset] = value
        self._invalidate_diff_preview("wdl-change")
        self._update_save_state()



class _MatchFlagMixin:

    _FLAG_TYPES = (("flag.3v", "3v"),("flag.3h", "3h"),)

    def _get_flag_types(self):
        return [(self.tr(key), code) for key, code in self._FLAG_TYPES]

    def _match_flag_config(self):
        if not self._supported_loaded():
            return None
        config = self.profile.get("match_flag")
        if not isinstance(config, dict):
            return None
        return config

    def _flag_offsets_valid(self):
        mf = self._match_flag_config()
        if mf is None:
            return False

        detect_offset = mf.get("detect_offset")
        color_offsets = mf.get("color_offsets")
        band_offsets  = mf.get("band_offsets")
        type_sets     = mf.get("types")

        if (
            not isinstance(detect_offset, int)
            or not isinstance(color_offsets, (tuple, list))
            or len(color_offsets) != 3
            or not isinstance(band_offsets, (tuple, list))
            or len(band_offsets) != 3
            or not isinstance(type_sets, dict)
            or not type_sets
        ):
            return False

        ranges = [(detect_offset, 1)]
        for off in color_offsets:
            if not isinstance(off, int):
                return False
            ranges.append((off, 1))

        for off in band_offsets:
            if not isinstance(off, int):
                return False

        for patches in type_sets.values():
            if not isinstance(patches, dict):
                return False
            patch_values = list(patches.values())
            if len(patch_values) != len(band_offsets):
                return False
            for band_offset, patch_hex in zip(band_offsets, patch_values):
                try:
                    patch = bytes.fromhex(patch_hex)
                except (TypeError, ValueError):
                    return False
                ranges.append((band_offset, len(patch)))

        return all(
            off >= 0 and off + size <= len(self.exe_data)
            for off, size in ranges
        )

    def _detect_flag_type(self):
        mf = self._match_flag_config()
        if mf is None or not self._flag_offsets_valid():
            return None

        band_offsets = tuple(mf["band_offsets"])
        for type_key, patches in mf["types"].items():
            if not isinstance(patches, dict):
                continue
            patch_values = list(patches.values())
            if len(patch_values) != len(band_offsets):
                continue
            if all(
                bytes(self.exe_data[band_offset:band_offset + len(expected)]) == expected
                for band_offset, expected in (
                    (off, bytes.fromhex(hex_str))
                    for off, hex_str in zip(band_offsets, patch_values)
                )
            ):
                return type_key
        return None

    def _detect_flag_colors(self):
        mf = self._match_flag_config()
        if mf is None or not self._flag_offsets_valid():
            return [0, 0, 0]

        detect_offset = mf["detect_offset"]
        color_offsets = tuple(mf["color_offsets"])
        first_color = 0 if self.exe_data[detect_offset] == 0x2A else self.exe_data[color_offsets[0]]
        return [first_color, self.exe_data[color_offsets[1]], self.exe_data[color_offsets[2]]]

    def _get_font_color_offsets(self, mf):
        """Return a list of all font color offsets from the profile (supports singular and plural key)."""
        raw = mf.get("font_color_offsets") or mf.get("font_color_offset")
        if raw is None:
            return []
        return list(raw) if not isinstance(raw, int) else [raw]

    def _detect_flag_font_color(self):
        mf = self._match_flag_config()
        if mf is None or not self._flag_offsets_valid():
            return 0
        offsets = self._get_font_color_offsets(mf)
        first = next((o for o in offsets if isinstance(o, int) and 0 <= o < len(self.exe_data)), None)
        if first is None:
            return 0
        value = self.exe_data[first]
        return value if 0 <= value < len(_PAL_NORMAL20) else 0


    def _sync_flag_widget(self):
        if not hasattr(self, "flag_container"):
            return
        if self._flag_offsets_valid():
            if not self.flag_container.winfo_manager():
                self.flag_container.pack(fill=tk.X, pady=6)
            self._flag_type_combo.config(state="readonly")
            return
        self._hide_flag_palette()
        self._flag_type_combo.config(state=tk.DISABLED)
        self.flag_container.pack_forget()
        self._flag_type_var.set("")
        self._flag_last_valid_type = None
        self._flag_selected_band = None

    def _read_flag_from_exe(self):
        type_key = self._detect_flag_type()
        self._flag_colors = self._detect_flag_colors()
        self._flag_font_color = self._detect_flag_font_color()
        self._flag_selected_band = None
        self._hide_flag_palette()

        if type_key is not None:
            for label, key in self._get_flag_types():
                if key == type_key:
                    self._flag_type_var.set(label)
                    self._flag_last_valid_type = type_key
                    break
        else:
            self._flag_type_var.set("")
            self._flag_last_valid_type = None

        self._sync_flag_widget()
        self._draw_flag_preview()

    def _on_flag_type_changed(self, event=None):
        label = self._flag_type_var.get()
        type_key = next((k for lbl, k in self._get_flag_types() if lbl == label), None)
        if type_key is None or not self._flag_offsets_valid():
            return

        mf = self._match_flag_config()
        band_offsets = tuple(mf["band_offsets"])
        patches = mf["types"].get(type_key)
        if not isinstance(patches, dict):
            return

        for band_offset, hex_str in zip(band_offsets, patches.values()):
            data = bytes.fromhex(hex_str)
            self.exe_data[band_offset:band_offset + len(data)] = data

        self._flag_last_valid_type = type_key
        self._flag_selected_band = None
        self._hide_flag_palette()
        self._draw_flag_preview()
        self._invalidate_diff_preview("flag-type-change")
        self._update_save_state()

    def _commit_flag_color(self, band_index, pal_index: int):
        if not self._flag_offsets_valid():
            return

        mf = self._match_flag_config()

        if band_index == "title":
            offsets = self._get_font_color_offsets(mf)
            written = False
            for font_color_offset in offsets:
                if not isinstance(font_color_offset, int):
                    continue
                if not 0 <= font_color_offset < len(self.exe_data):
                    continue
                self.exe_data[font_color_offset] = pal_index
                written = True
            if not written:
                return
            self._flag_font_color = pal_index
        else:
            color_offsets = tuple(mf["color_offsets"])
            if not isinstance(band_index, int) or not 0 <= band_index < len(color_offsets):
                return
            self._flag_colors[band_index] = pal_index
            if band_index == 0:
                detect_offset = mf["detect_offset"]
                if pal_index == 0:
                    self.exe_data[detect_offset] = 0x2A
                    self.exe_data[color_offsets[0]] = 0xC0
                else:
                    self.exe_data[detect_offset] = 0xB0
                    self.exe_data[color_offsets[0]] = pal_index
            else:
                self.exe_data[color_offsets[band_index]] = pal_index

        self._hide_flag_palette()
        self._flag_selected_band = None
        self._draw_flag_preview()
        self._invalidate_diff_preview("flag-color-change")
        self._update_save_state()

    def _hide_flag_palette(self):
        popup = getattr(self, "_flag_palette_popup", None)
        self._flag_palette_popup = None
        self._flag_pal_canvas = None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _show_flag_palette(self):
        if not hasattr(self, "_flag_canvas") or self._flag_selected_band is None:
            return

        self._hide_flag_palette()

        popup = tk.Toplevel(self.root)
        popup.withdraw()
        popup.configure(bg="#888888", bd=1, relief=tk.SOLID)
        popup.overrideredirect(True)
        popup.transient(self.root)

        pal  = list(_PAL_NORMAL20)
        cols = 16
        sq   = 14
        rows = max(1, (len(pal) + cols - 1) // cols)

        canvas = tk.Canvas(
            popup,
            width=cols * sq,
            height=rows * sq,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        canvas.pack(padx=1, pady=1)

        for i, (r, g, b) in enumerate(pal):
            cx = (i % cols) * sq
            cy = (i // cols) * sq
            canvas.create_rectangle(
                cx, cy, cx + sq, cy + sq,
                fill=f"#{r:02X}{g:02X}{b:02X}",
                outline="",
                tags=f"fpc_{i}",
            )

        self._flag_palette_popup = popup
        self._flag_pal_canvas    = canvas
        self._flag_pal_sq        = sq
        self._flag_pal_cols      = cols

        canvas.bind("<Button-1>", self._on_flag_palette_click)
        popup.bind("<Escape>", lambda _event: self._hide_flag_palette())

        self.root.update_idletasks()
        popup.update_idletasks()

        x = self._flag_canvas.winfo_rootx() + self._flag_canvas.winfo_width() + 8
        y = self._flag_canvas.winfo_rooty()

        screen_w = popup.winfo_screenwidth()
        screen_h = popup.winfo_screenheight()
        popup_w  = cols * sq + 2
        popup_h  = rows * sq + 2

        if x + popup_w > screen_w:
            x = max(0, self._flag_canvas.winfo_rootx() - popup_w - 8)
        if y + popup_h > screen_h:
            y = max(0, screen_h - popup_h - 8)

        popup.geometry(f"+{x}+{y}")
        popup.deiconify()
        popup.lift()

    def _draw_flag_preview(self):
        if not hasattr(self, "_flag_canvas"):
            return
        c        = self._flag_canvas
        c.delete("all")
        w        = int(c["width"])
        h        = int(c["height"])
        pal      = list(_PAL_NORMAL20)
        type_key = self._flag_last_valid_type

        def _palette_color(idx, fallback="#000000"):
            if 0 <= idx < len(pal):
                r, g, b = pal[idx]
                return f"#{r:02X}{g:02X}{b:02X}"
            return fallback

        def _band_color(band_idx):
            idx = self._flag_colors[band_idx] if band_idx < len(self._flag_colors) else 0
            return _palette_color(idx)

        if type_key == "3v":
            bw = w // 3
            for i in range(3):
                x0      = i * bw
                x1      = x0 + bw if i < 2 else w
                col     = _band_color(i)
                outline = "#FFFF00" if self._flag_selected_band == i else ""
                width   = 2 if self._flag_selected_band == i else 0
                c.create_rectangle(x0, 0, x1, h, fill=col, outline=outline, width=width)
        
        elif type_key == "3h":
            bh = h // 3
            for i in range(3):
                y0      = i * bh
                y1      = y0 + bh if i < 2 else h
                col     = _band_color(i)
                outline = "#FFFF00" if self._flag_selected_band == i else ""
                width   = 2 if self._flag_selected_band == i else 0
                c.create_rectangle(0, y0, w, y1, fill=col, outline=outline, width=width)
        
        else:
            c.create_rectangle(0, 0, w, h, fill="#CCCCCC", outline="")
            c.create_text(w // 2, h // 2, text="?", fill="#888888",font=("Segoe UI", 14, "bold"))
            return

        title_color    = _palette_color(getattr(self, "_flag_font_color", 0), "#FFFFFF")
        title_selected = self._flag_selected_band == "title"
        title_x, title_y = w // 2, h // 2

        if title_selected:
            bbox = c.create_text(title_x, title_y, text="title",font=("Segoe UI", 8, "bold"), fill=title_color)
            x0, y0, x1, y1 = c.bbox(bbox)
            pad_x, pad_y = 4, 2
            c.tag_lower(c.create_rectangle(x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y,outline=title_color, width=2,), bbox)
        else:
            c.create_text(title_x, title_y, text="title",font=("Segoe UI", 8, "bold"), fill=title_color)

    def _on_flag_canvas_click(self, event):
        if not hasattr(self, "_flag_canvas"):
            return
        c        = self._flag_canvas
        w        = int(c["width"])
        h        = int(c["height"])
        type_key = self._flag_last_valid_type

        if type_key not in {"3v", "3h"}:
            return

        center_x, center_y = w / 2, h / 2
        if abs(event.x - center_x) <= 20 and abs(event.y - center_y) <= 8:
            self._flag_selected_band = "title"
            self._draw_flag_preview()
            self._show_flag_palette()
            return

        if type_key == "3v":
            band = min(event.x // (w // 3), 2)
        else:
            band = min(event.y // (h // 3), 2)

        self._flag_selected_band = band
        self._draw_flag_preview()
        self._show_flag_palette()

    def _on_flag_palette_click(self, event):
        if self._flag_selected_band is None:
            return
        canvas = getattr(self, "_flag_pal_canvas", None)
        if canvas is None:
            return
        sq   = self._flag_pal_sq
        cols = self._flag_pal_cols
        idx  = (event.y // sq) * cols + (event.x // sq)
        if not 0 <= idx < len(list(_PAL_NORMAL20)):
            return
        self._commit_flag_color(self._flag_selected_band, idx)



def _parse_masked_hex(hex_str):
    """'AABB??CC' -> [0xAA, 0xBB, None, 0xCC]; None = byte jolly."""
    s = "".join(hex_str.split()).upper()
    if len(s) % 2:
        raise ValueError("lunghezza esadecimale dispari")
    return [None if s[i:i + 2] == "??" else int(s[i:i + 2], 16) for i in range(0, len(s), 2)]


def _masked_equal(data, offset, pattern):
    return all(p is None or data[offset + i] == p for i, p in enumerate(pattern))


class _20TeamsMixin:

    def _teams_config(self):
        if not self._supported_loaded():
            return None, None, None
        teams_cfg = self.profile.get("teams")
        if not isinstance(teams_cfg, dict):
            return None, None, None
        offset = teams_cfg.get("offset")
        teams_dict = teams_cfg.get("number")
        if not isinstance(offset, int) or not isinstance(teams_dict, dict):
            return None, None, None
        return teams_cfg, offset, teams_dict

    def _teams_offset(self):
        _, offset, teams_dict = self._teams_config()
        if offset is None or teams_dict is None:
            return None
        sample_hex = next(iter(teams_dict.values()), "")
        byte_len = len(_parse_masked_hex(sample_hex)) if sample_hex else 16
        if offset < 0 or offset + byte_len > len(self.exe_data):
            return None
        return offset

    def _sync_teams_widget(self):
        if not hasattr(self, "teams_combo"):
            return
        if self._teams_offset() is not None:
            if not self.teams_container.winfo_manager():
                self.teams_container.pack(fill=tk.X, pady=6)
            self.teams_combo.config(state="readonly")
            return
        self.teams_combo.config(state=tk.DISABLED)
        self.teams_container.pack_forget()
        self.teams_var.set("")
        self._last_valid_teams = None

    def _revert_teams(self):
        self.teams_var.set("" if self._last_valid_teams is None else str(self._last_valid_teams))

    def _read_teams_from_exe(self):
        _, offset, teams_dict = self._teams_config()
        if offset is None or teams_dict is None or self._teams_offset() is None:
            self._last_valid_teams = None
            self.teams_var.set("")
        else:
            matched_key = None
            for key, hex_str in teams_dict.items():
                pattern = _parse_masked_hex(hex_str)
                if offset + len(pattern) <= len(self.exe_data) and _masked_equal(self.exe_data, offset, pattern):
                    matched_key = key
                    break

            self._last_valid_teams = matched_key
            self.teams_var.set(matched_key if matched_key is not None else "")
        self._sync_teams_widget()

    def _winter_break_config(self):
        """{team_count: ((offset, 'HEX'), ...)} or None (only profiles that define teams.winter_break)."""
        teams_cfg, offset, _ = self._teams_config()
        if teams_cfg is None:
            return None
        cfg = teams_cfg.get("winter_break")
        return cfg if isinstance(cfg, dict) and cfg else None

    def _winter_break_state_ok(self, cfg):
        """Every patched immediate must hold one of the known values (original or already patched)."""
        for off in {o for patches in cfg.values() for o, _ in patches}:
            known = {bytes.fromhex(h) for patches in cfg.values() for o, h in patches if o == off}
            size = len(next(iter(known)))
            if off + size > len(self.exe_data) or bytes(self.exe_data[off:off + size]) not in known:
                return False
        return True

    def _apply_winter_break(self, key):
        """Align the 'Pausa invernale' window to the calendar chosen for `key` teams. True if bytes changed."""
        cfg = self._winter_break_config()
        if cfg is None or key not in cfg:
            return False
        if not self._winter_break_state_ok(cfg):
            print("[winter_break] unexpected bytes at the patch sites: window NOT updated")
            return False
        changed = False
        for off, hex_str in cfg[key]:
            new = bytes.fromhex(hex_str)
            if bytes(self.exe_data[off:off + len(new)]) != new:
                self.exe_data[off:off + len(new)] = new
                changed = True
        return changed

    def _winter_break_changed(self):
        cfg = self._winter_break_config()
        if cfg is None:
            return False
        return any(self._range_changed(off, len(bytes.fromhex(h)))
                   for patches in cfg.values() for off, h in patches)

    def _commit_teams(self, event=None):
        _, offset, teams_dict = self._teams_config()
        if offset is None or teams_dict is None or self._teams_offset() is None:
            return
        key = self.teams_var.get().strip()
        if key not in teams_dict:
            self._revert_teams()
            return
        pattern = _parse_masked_hex(teams_dict[key])
        if offset + len(pattern) > len(self.exe_data):
            return
        if _masked_equal(self.exe_data, offset, pattern):
            self._last_valid_teams = key
            if self._apply_winter_break(key):
                self._invalidate_diff_preview("teams-change")
                self._update_save_state()
            return
        for i, p in enumerate(pattern):
            if p is not None:
                self.exe_data[offset + i] = p
        self._apply_winter_break(key)
        self.teams_var.set(key)
        self._last_valid_teams = key
        self._invalidate_diff_preview("teams-change")
        self._update_save_state()


class _GoalFramesMixin:

    _GOAL_FRAMES_GAP = 3

    def _goal_frames_config(self):
        if not self._supported_loaded():
            return None, None
        cfg = self.profile.get("tore_255")
        if not isinstance(cfg, dict):
            return None, None
        offsets = cfg.get("tore_offsets")
        codes = cfg.get("tore_code")
        if not isinstance(offsets, (tuple, list)) or not offsets or not isinstance(codes, dict) or not codes:
            return None, None
        if not all(isinstance(off, int) for off in offsets):
            return None, None
        for code in codes.values():
            if not isinstance(code, (tuple, list)) or len(code) != 2:
                return None, None
        return offsets, codes

    def _goal_frames_slot_matches(self, offset, code):
        gap = self._GOAL_FRAMES_GAP
        return (
            self.exe_data[offset] == code[0]
            and self.exe_data[offset + gap] == code[1]
        )

    def _goal_frames_offset(self):
        offsets, codes = self._goal_frames_config()
        if offsets is None or codes is None:
            return None
        gap = self._GOAL_FRAMES_GAP
        for off in offsets:
            if off < 0 or off + gap + 1 > len(self.exe_data):
                return None
            if not any(self._goal_frames_slot_matches(off, code) for code in codes.values()):
                return None
        return offsets[0]

    def _goal_frames_ranges(self):
        offsets, _ = self._goal_frames_config()
        if offsets is None or self._goal_frames_offset() is None:
            return []
        gap = self._GOAL_FRAMES_GAP
        return [(off, gap + 1) for off in offsets]

    def _goal_frames_changed(self) -> bool:
        return any(self._range_changed(off, size) for off, size in self._goal_frames_ranges())

    def _sync_goal_frames_widget(self):
        if not hasattr(self, "goal_frames_combo"):
            return
        if self._goal_frames_offset() is not None:
            if not self.goal_frames_container.winfo_manager():
                kwargs = {"fill": tk.X, "pady": 6}
                if self.teams_container.winfo_manager():
                    kwargs["after"] = self.teams_container
                self.goal_frames_container.pack(**kwargs)
            self.goal_frames_combo.config(state="readonly")
            return
        self.goal_frames_combo.config(state=tk.DISABLED)
        self.goal_frames_container.pack_forget()
        self.goal_frames_var.set("")
        self._last_valid_goal_frames = None

    def _revert_goal_frames(self):
        self.goal_frames_var.set("" if self._last_valid_goal_frames is None else str(self._last_valid_goal_frames))

    def _read_goal_frames_from_exe(self):
        offsets, codes = self._goal_frames_config()
        if offsets is None or codes is None or self._goal_frames_offset() is None:
            self._last_valid_goal_frames = None
            self.goal_frames_var.set("")
        else:
            matched_key = None
            for key, code in codes.items():
                if all(self._goal_frames_slot_matches(off, code) for off in offsets):
                    matched_key = key
                    break
            self._last_valid_goal_frames = matched_key
            self.goal_frames_var.set(matched_key if matched_key is not None else "")
        self._sync_goal_frames_widget()

    def _commit_goal_frames(self, event=None):
        offsets, codes = self._goal_frames_config()
        if offsets is None or codes is None or self._goal_frames_offset() is None:
            return
        key = self.goal_frames_var.get().strip()
        if key not in codes:
            self._revert_goal_frames()
            return
        first, second = codes[key]
        gap = self._GOAL_FRAMES_GAP
        if all(self._goal_frames_slot_matches(off, codes[key]) for off in offsets):
            self.goal_frames_var.set(key)
            self._last_valid_goal_frames = key
            return
        for off in offsets:
            self.exe_data[off] = first
            self.exe_data[off + gap] = second
        self.goal_frames_var.set(key)
        self._last_valid_goal_frames = key
        self._invalidate_diff_preview("goal-frames-change")
        self._update_save_state()


class _SustMixin:

    _SUBST_GK_VALUES = (1, 2)
    _SUBST_VALUES    = (2, 3, 4)

    def _subst_gk_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("subst_gk_offset")
        if not isinstance(offset, int):
            return None
        if offset < 0 or offset + 1 > len(self.exe_data):
            return None
        if self.exe_data[offset] not in self._SUBST_GK_VALUES:
            return None
        return offset

    def _subst_offset(self):
        if not self._supported_loaded():
            return None
        offset = self.profile.get("subst_offset")
        if not isinstance(offset, int):
            return None
        if offset < 0 or offset + 1 > len(self.exe_data):
            return None
        if self.exe_data[offset] not in self._SUBST_VALUES:
            return None
        return offset

    def _subst_offsets_valid(self):
        return self._subst_gk_offset() is not None or self._subst_offset() is not None

    def _sync_subst_widget(self):
        if not hasattr(self, "subst_gk_combo"):
            return
        gk_off   = self._subst_gk_offset()
        sub_off  = self._subst_offset()
        if gk_off is not None or sub_off is not None:
            if not self.subst_container.winfo_manager():
                self.subst_container.pack(fill=tk.X, pady=6)
            self.subst_gk_combo.config(state="readonly" if gk_off is not None else tk.DISABLED)
            self.subst_combo.config(state="readonly" if sub_off is not None else tk.DISABLED)
            return
        self.subst_gk_combo.config(state=tk.DISABLED)
        self.subst_combo.config(state=tk.DISABLED)
        self.subst_container.pack_forget()
        self.subst_gk_var.set("")
        self.subst_var.set("")
        self._last_valid_subst_gk = None
        self._last_valid_subst    = None

    def _revert_subst_gk(self):
        self.subst_gk_var.set(
            "" if self._last_valid_subst_gk is None else str(self._last_valid_subst_gk)
        )

    def _revert_subst(self):
        self.subst_var.set(
            "" if self._last_valid_subst is None else str(self._last_valid_subst)
        )

    def _read_subst_from_exe(self):
        gk_off = self._subst_gk_offset()
        if gk_off is None:
            self._last_valid_subst_gk = None
            self.subst_gk_var.set("")
        else:
            val = self.exe_data[gk_off]
            self._last_valid_subst_gk = val
            self.subst_gk_var.set(str(val))

        sub_off = self._subst_offset()
        if sub_off is None:
            self._last_valid_subst = None
            self.subst_var.set("")
        else:
            val = self.exe_data[sub_off]
            self._last_valid_subst = val
            self.subst_var.set(str(val))

        self._sync_subst_widget()

    def _commit_subst_gk(self, event=None):
        offset = self._subst_gk_offset()
        if offset is None:
            return
        raw = self.subst_gk_var.get().strip()
        if not raw.isdigit():
            self._revert_subst_gk()
            return
        value = int(raw)
        if value not in self._SUBST_GK_VALUES:
            self._revert_subst_gk()
            return
        self.subst_gk_var.set(str(value))
        self._last_valid_subst_gk = value
        if self.exe_data[offset] == value:
            return
        self.exe_data[offset] = value
        self._invalidate_diff_preview("subst-gk-change")
        self._update_save_state()

    def _commit_subst(self, event=None):
        offset = self._subst_offset()
        if offset is None:
            return
        raw = self.subst_var.get().strip()
        if not raw.isdigit():
            self._revert_subst()
            return
        value = int(raw)
        if value not in self._SUBST_VALUES:
            self._revert_subst()
            return
        self.subst_var.set(str(value))
        self._last_valid_subst = value
        if self.exe_data[offset] == value:
            return
        self.exe_data[offset] = value
        self._invalidate_diff_preview("subst-change")
        self._update_save_state()


class _CreditsMixin:

    _CREDITS_GROUP_LABELS = (
        ("top_labels", "Top labels"),
        ("top_names", "Top names"),
        ("labels", "Labels"),
        ("names", "Names"),
    )
    _CREDITS_FONT_CHOICES = ("1 - FLOW", "2 - MICRO4")

    def _credits_config(self):
        if not self._supported_loaded():
            return None
        config = self.profile.get("credits")
        return config if isinstance(config, dict) else None

    def _credits_file_offset(self, ds_offset):
        config = self._credits_config()
        if config is None:
            return None
        ds_start = self.profile.get("ds_start")
        if not isinstance(ds_start, int):
            return None
        offset = ds_start + int(ds_offset)
        if offset < 0 or offset >= len(self.exe_data):
            return None
        return offset

    def _credits_font_name(self, value):
        config = self._credits_config()
        if config is None:
            return None
        for name, font_value in config.get("font_values", {}).items():
            if int(font_value) == int(value):
                return name
        return None

    def _credits_font_value(self, font_name):
        config = self._credits_config()
        if config is None:
            return None
        return config.get("font_values", {}).get(font_name)

    def _credits_font_bytes(self, font_name):
        if not self.profile_name or font_name not in EXE_FONT_PROFILES.get(self.profile_name, {}).get("fonts", {}):
            raise CharmapEncodeError(f"Font profile unavailable: {font_name}")
        font_profile = EXE_FONT_PROFILES[self.profile_name]["fonts"][font_name]
        first = int(font_profile.get("ascii_start", 0x20))
        count = int(font_profile.get("num_ptrs", 95))
        return set(range(first, first + count))

    def _credits_charmap(self, font_name):
        charmap = {}
        try:
            charmap.update(self._game_cfg().get("charmaps", {}).get(font_name, {}))
        except Exception:
            pass
        config = self._credits_config() or {}
        charmap.update(config.get("charmap_overrides", {}))
        return charmap

    def _credits_decode(self, raw_xored, font_name):
        key = int(self._credits_config()["xor_key"])
        raw = bytes(value ^ key for value in raw_xored)
        return charmap_decode(raw, self._credits_charmap(font_name))

    def _credits_encode(self, text, font_name):
        if "\x00" in text or "\r" in text or "\n" in text:
            raise CharmapEncodeError("NUL and line breaks are not allowed in a Credits string")
        encoded = charmap_encode(
            text,
            self._credits_charmap(font_name),
            allowed_bytes=self._credits_font_bytes(font_name),
        )
        key = int(self._credits_config()["xor_key"])
        return bytes(value ^ key for value in encoded) + b"\x00"

    @staticmethod
    def _credits_read_terminated(data, start, limit):
        if start < 0 or limit > len(data) or start >= limit:
            raise ValueError("Credits string range is outside the EXE")
        end = data.find(b"\x00", start, limit)
        if end < 0:
            raise ValueError(f"Unterminated Credits string at {start:#x}")
        return bytes(data[start:end]), end + 1

    def _credits_legacy_code_matches(self, config):
        for group_name in config["group_order"]:
            group = config["groups"][group_name]
            site = int(group["code_site"])
            expected = group["legacy_code"]
            if bytes(self.exe_data[site:site + len(expected)]) != expected:
                return False
        return True

    def _credits_packed_code_matches(self, config):
        labels_group = config["groups"].get("labels", {})
        count_site = labels_group.get("count_site")
        if count_site is not None:
            count_value = int(self.exe_data[int(count_site)])
            allowed_counts = {
                int(labels_group.get("legacy_count", labels_group["count"])),
                int(labels_group["count"]),
            }
            if count_value not in allowed_counts:
                return False

        segment = int(config["data_segment"]).to_bytes(2, "little")
        helper_ds = int(config["helper_ds"])
        helper_file = self._credits_file_offset(helper_ds)
        old_helper_ds = config.get("legacy_helper_ds")
        old_helper_file = self._credits_file_offset(old_helper_ds) if old_helper_ds is not None else None
        stable_helper = config["helper_code"]
        compact_helper = config.get("compact_helper_code", b"")
        old_helper = config.get("legacy_helper_code", b"")

        candidates = []
        if (helper_file is not None and
                bytes(self.exe_data[helper_file:helper_file + len(stable_helper)]) == stable_helper):
            candidates.append(("stable_names_footer", helper_ds, None, None))

        # FIX6/FIX7 wrote a compact helper containing an unrelocated FAR CALL.
        # It is accepted for reading only; the next commit rewrites the safe
        # helper and its original call-site marker.
        if (helper_file is not None and compact_helper and
                bytes(self.exe_data[helper_file:helper_file + len(compact_helper)]) == compact_helper):
            names_group = config["groups"]["names"]
            names_font_site = int(names_group["code_site"]) + 6
            names_font_value = int(self.exe_data[names_font_site])
            names_font = self._credits_font_name(names_font_value)
            if names_font is not None:
                candidates.append(("compact_names_font", helper_ds, names_font, names_font_value))

        if (old_helper_file is not None and old_helper and
                bytes(self.exe_data[old_helper_file:old_helper_file + len(old_helper)]) == old_helper):
            candidates.append(("legacy", int(old_helper_ds), None, None))

        for variant, candidate_helper_ds, candidate_names_font, names_font_value in candidates:
            helper_off = candidate_helper_ds.to_bytes(2, "little")
            all_groups_match = True
            for group_name in config["group_order"]:
                group = config["groups"][group_name]
                site = int(group["code_site"])
                length = int(group["code_length"])
                raw = bytes(self.exe_data[site:site + length])
                if len(raw) != length or raw[0] != 0xB8:
                    all_groups_match = False
                    break

                trailing = b"\x90" * (length - (3 + 1 + int(group.get("helper_call_padding", 3)) + 5))
                if variant in ("stable_names_footer", "compact_names_font"):
                    if group_name == "names":
                        if variant == "stable_names_footer":
                            marker = b"\x57\xBF\x01\x00"
                        else:
                            marker = b"\x57\xBF\x01" + bytes((names_font_value,))
                    else:
                        marker = b"\x57\x31\xFF"
                    expected_tail = marker + b"\x1E\x9A" + helper_off + segment + trailing
                    accepted = (expected_tail,)
                else:
                    call_padding = int(group.get("helper_call_padding", 3))
                    expected_tail = (
                        b"\x1E" + b"\x90" * call_padding + b"\x9A"
                        + helper_off + segment + trailing
                    )
                    if group_name == "names":
                        legacy_tail = b"\xB9" + segment + b"\x51\x90\x9A" + helper_off + segment + b"\x90\x90"
                        previous_fix_tail = (
                            b"\x1E\x90\x90\x90\x9A" + helper_off + segment + b"\x90\x90\x90"
                        )
                        accepted = (expected_tail, legacy_tail, previous_fix_tail)
                    else:
                        legacy_tail = b"\xB9" + segment + b"\x51\x9A" + helper_off + segment + b"\x90\x90"
                        accepted = (expected_tail, legacy_tail)

                if raw[3:] not in accepted:
                    all_groups_match = False
                    break

                relocation_site = site + int(group["relocation_delta"])
                if bytes(self.exe_data[relocation_site:relocation_site + 2]) != segment:
                    all_groups_match = False
                    break

            if all_groups_match:
                self._credits_packed_names_use_footer_font = (variant == "stable_names_footer")
                self._credits_packed_names_font = candidate_names_font
                return True

        return False

    def _credits_get_font_selections(self):
        config = self._credits_config()
        if config is None:
            return None
        sites = config["font_sites"]
        main_value = self.exe_data[int(sites["main"])]
        footer_value = self.exe_data[int(sites["footer"])]
        main_font = self._credits_font_name(main_value)
        footer_font = self._credits_font_name(footer_value)
        if main_font is None or footer_font is None:
            raise ValueError("Unsupported Credits font selector in this EXE")
        return main_font, footer_font

    def _credits_read_legacy(self, config, main_font, footer_font):
        texts = {name: [] for name in config["group_order"]}
        for group_name in config["group_order"]:
            group = config["groups"][group_name]
            base = int(group["legacy_start_ds"])
            stride = int(group["legacy_stride"])
            slot_size = int(group["legacy_slot_size"])
            # The fixed-slot format has six lower labels. The editor exposes
            # seven fields in every format, so the seventh legacy field starts
            # empty and becomes part of the packed pool on the first edit.
            read_count = int(group.get("legacy_count", group["count"]))
            for index in range(read_count):
                file_start = self._credits_file_offset(base + index * stride)
                raw, _next = self._credits_read_terminated(
                    self.exe_data, file_start, file_start + slot_size
                )
                texts[group_name].append(self._credits_decode(raw, main_font))
            while len(texts[group_name]) < int(group["count"]):
                texts[group_name].append("")

        footer = config["footer"]
        footer_start = self._credits_file_offset(footer["legacy_start_ds"])
        raw, _next = self._credits_read_terminated(
            self.exe_data, footer_start, footer_start + int(footer["legacy_slot_size"])
        )
        return texts, self._credits_decode(raw, footer_font)

    def _credits_read_packed(self, config, main_font, footer_font):
        start = self._credits_file_offset(config["pool_start_ds"])
        pool_end = self._credits_file_offset(config.get("pool_end_ds", int(config["pool_start_ds"]) + int(config["pool_capacity"])))
        if start is None or pool_end is None or pool_end != start + int(config["pool_capacity"]):
            raise ValueError("Credits pool is outside the EXE")

        labels_group = config["groups"].get("labels", {})
        count_site = labels_group.get("count_site")
        label_counts = [int(labels_group["count"])]
        if count_site is not None:
            stored_count = int(self.exe_data[int(count_site)])
            allowed_counts = {
                int(labels_group.get("legacy_count", labels_group["count"])),
                int(labels_group["count"]),
            }
            if stored_count not in allowed_counts:
                raise ValueError(
                    f"Unsupported Credits count for labels: {stored_count}"
                )
            label_counts = [stored_count] + [
                value for value in sorted(allowed_counts) if value != stored_count
            ]

        errors = []
        names_font = getattr(self, "_credits_packed_names_font", None)
        if names_font is None:
            names_font = (
                footer_font if getattr(self, "_credits_packed_names_use_footer_font", False)
                else main_font
            )
        for labels_count in label_counts:
            texts = {name: [] for name in config["group_order"]}
            expected_bases = {}
            cursor = start
            try:
                for group_name in config["group_order"]:
                    expected_bases[group_name] = cursor - int(self.profile["ds_start"])
                    group = config["groups"][group_name]
                    read_count = (
                        labels_count if group_name == "labels"
                        else int(group["count"])
                    )
                    group_font = names_font if group_name == "names" else main_font
                    for _index in range(read_count):
                        raw, cursor = self._credits_read_terminated(
                            self.exe_data, cursor, pool_end
                        )
                        texts[group_name].append(self._credits_decode(raw, group_font))
                    while len(texts[group_name]) < int(group["count"]):
                        texts[group_name].append("")

                footer_base = cursor - int(self.profile["ds_start"])
                raw, cursor = self._credits_read_terminated(
                    self.exe_data, cursor, pool_end
                )
                footer_text = self._credits_decode(raw, footer_font)

                for group_name, expected_base in expected_bases.items():
                    group = config["groups"][group_name]
                    site = int(group["code_site"])
                    actual_base = int.from_bytes(
                        self.exe_data[site + 1:site + 3], "little"
                    )
                    if actual_base != expected_base:
                        raise ValueError(
                            f"Credits group base mismatch for {group_name}"
                        )
                footer_site = int(config["footer"]["pointer_site"])
                actual_footer = int.from_bytes(
                    self.exe_data[footer_site:footer_site + 2], "little"
                )
                if actual_footer != footer_base:
                    raise ValueError("Credits footer pointer does not match the packed pool")
                if cursor - start > int(config["pool_capacity"]):
                    raise ValueError("Packed Credits strings exceed their pool")
                return texts, footer_text
            except ValueError as exc:
                errors.append(str(exc))

        raise ValueError(errors[0] if errors else "Invalid packed Credits pool")

    def _credits_current_texts(self):
        groups = {
            name: [var.get() for var in vars_]
            for name, vars_ in self._credits_vars.items()
        }
        return groups, self.credits_footer_var.get()

    def _credits_build_payload(self, groups, footer_text, main_font, footer_font, config, names_font=None):
        payload = bytearray()
        bases = {}
        start_ds = int(config["pool_start_ds"])
        if names_font is None:
            names_font = footer_font
        for group_name in config["group_order"]:
            bases[group_name] = start_ds + len(payload)
            group = config["groups"][group_name]
            items = list(groups[group_name])
            expected_count = int(group["count"])
            if len(items) > expected_count:
                raise ValueError(f"Too many Credits strings in {group_name}")
            items.extend([""] * (expected_count - len(items)))
            group_font = names_font if group_name == "names" else main_font
            for text in items:
                payload.extend(self._credits_encode(text, group_font))
        footer_base = start_ds + len(payload)
        payload.extend(self._credits_encode(footer_text, footer_font))
        capacity = int(config["pool_capacity"])
        if len(payload) > capacity:
            raise ValueError(f"POOL_OVERFLOW:{len(payload)}:{capacity}")
        return bytes(payload), bases, footer_base

    def _credits_code_patch(self, config, groups, footer_base, main_font, footer_font):
        writes = []
        segment = int(config["data_segment"]).to_bytes(2, "little")
        helper_off = int(config["helper_ds"]).to_bytes(2, "little")
        for group_name in config["group_order"]:
            group = config["groups"][group_name]
            base = groups[group_name]
            site = int(group["code_site"])
            code_length = int(group["code_length"])
            # Save DI before using it as a one-call-site marker. The names
            # loop sets DI=1, all other loops set DI=0; the helper restores DI.
            if group_name == "names":
                marker = b"\x57\xBF\x01\x00"  # push di; mov di,1
            else:
                marker = b"\x57\x31\xFF"        # push di; xor di,di
            block = bytearray(b"\xB8" + int(base).to_bytes(2, "little"))
            block.extend(marker)
            block.extend(b"\x1E")  # push ds (must follow saved DI)
            block.extend(b"\x9A" + helper_off + segment)
            if len(block) > code_length:
                raise ValueError(f"Invalid Credits call-site patch length for {group_name}")
            block.extend(b"\x90" * (code_length - len(block)))
            if len(block) != code_length:
                raise ValueError(f"Invalid Credits call-site patch length for {group_name}")
            relocation_site = site + int(group["relocation_delta"])
            writes.append((site, bytes(block)))
            writes.append(("relocation", relocation_site))

        footer_site = int(config["footer"]["pointer_site"])
        writes.append((footer_site, int(footer_base).to_bytes(2, "little")))
        labels_group = config["groups"].get("labels", {})
        if labels_group.get("count_site") is not None:
            writes.append((int(labels_group["count_site"]), int(labels_group["count"])))
        font_sites = config["font_sites"]
        writes.append((int(font_sites["main"]), int(self._credits_font_value(main_font))))
        # This existing selector immediate is read by the names helper before
        # the lower-names loop and is still executed immediately before footer.
        writes.append((int(font_sites["footer"]), int(self._credits_font_value(footer_font))))
        return writes

    def _credits_set_status(self, used=None, error=None):
        if not hasattr(self, "credits_pool_label"):
            return
        config = self._credits_config()
        capacity = int(config["pool_capacity"]) if config else 0
        if error:
            self.credits_pool_label.config(text=error, foreground="#C0392B")
        elif used is not None:
            self.credits_pool_label.config(
                text=self.tr("credits.pool", used=used, capacity=capacity),
                foreground="#1E8449" if used <= capacity else "#C0392B",
            )

    def _credits_measure_current(self):
        config = self._credits_config()
        if config is None:
            return None
        try:
            main_font = self._credits_font_name(int(self.exe_data[int(config["font_sites"]["main"])]))
            footer_font = self._credits_font_name(int(self.exe_data[int(config["font_sites"]["footer"])]))
            groups, footer = self._credits_current_texts()
            payload, _bases, _footer_base = self._credits_build_payload(
                groups, footer, main_font, footer_font, config
            )
            return len(payload)
        except Exception:
            return None

    def _credits_text_changed(self, _event=None):
        if getattr(self, "_credits_loading", False):
            return
        if self._credits_mode not in ("legacy", "packed"):
            return
        self._commit_credits()

    def _credits_font_changed(self, _event=None):
        if getattr(self, "_credits_loading", False):
            return
        if self._credits_mode not in ("legacy", "packed"):
            return
        main_font = self._credits_combo_to_font(self.credits_main_font_var.get())
        footer_font = self._credits_combo_to_font(self.credits_footer_font_var.get())
        if main_font is None or footer_font is None:
            self._credits_restore_font_vars()
            return
        if not self._commit_credits():
            self._credits_restore_font_vars()

    def _credits_combo_to_font(self, label):
        return {self.tr("credits.font.flow"): "FLOW.FON", self.tr("credits.font.micro4"): "MICRO4.FON"}.get(label)

    def _credits_font_to_combo(self, font_name):
        key = "credits.font.flow" if font_name == "FLOW.FON" else "credits.font.micro4"
        return self.tr(key)

    def _credits_restore_font_vars(self):
        if getattr(self, "_credits_last_fonts", None):
            main_font, footer_font = self._credits_last_fonts
            self.credits_main_font_var.set(self._credits_font_to_combo(main_font))
            self.credits_footer_font_var.set(self._credits_font_to_combo(footer_font))

    def _commit_credits(self):
        config = self._credits_config()
        if config is None or self._credits_mode not in ("legacy", "packed"):
            return False
        main_font = self._credits_combo_to_font(self.credits_main_font_var.get())
        footer_font = self._credits_combo_to_font(self.credits_footer_font_var.get())
        if main_font is None or footer_font is None:
            self._credits_set_status(error=self.tr("credits.unsupported"))
            return False

        groups, footer_text = self._credits_current_texts()
        try:
            payload, bases, footer_base = self._credits_build_payload(
                groups, footer_text, main_font, footer_font, config
            )
        except ValueError as exc:
            message = str(exc)
            if message.startswith("POOL_OVERFLOW:"):
                _tag, used, capacity = message.split(":")
                self._credits_set_status(error=self.tr(
                    "credits.pool_overflow", used=int(used), capacity=int(capacity)
                ))
            else:
                self._credits_set_status(error=message)
            self._credits_input_valid = False
            self._update_save_state()
            return False
        except CharmapEncodeError as exc:
            self._credits_set_status(error=str(exc))
            self._credits_input_valid = False
            self._update_save_state()
            return False

        # All edits are staged first. The four relocation operands already exist
        # in the original MZ relocation table; no relocation record is added.
        try:
            relocation_sites = set(getattr(self, "relocation_sites", ()))
            for group_name in config["group_order"]:
                group = config["groups"][group_name]
                relocation_site = int(group["code_site"]) + int(group["relocation_delta"])
                if relocation_site not in relocation_sites:
                    raise ValueError(f"Missing pre-existing MZ relocation at {relocation_site:#x}")
            code_writes = self._credits_code_patch(
                config, bases, footer_base, main_font, footer_font
            )

            new_data = bytearray(self.exe_data)
            pool_start = self._credits_file_offset(config["pool_start_ds"])
            pool_end = self._credits_file_offset(config["pool_end_ds"])
            helper_start = self._credits_file_offset(config["helper_ds"])
            capacity = int(config["pool_capacity"])
            if pool_start is None or pool_end != pool_start + capacity:
                raise ValueError("Credits pool layout is inconsistent")
            if helper_start is None or helper_start < pool_end:
                raise ValueError("Credits helper overlaps the Credits pool")
            if helper_start + len(config["helper_code"]) > len(new_data):
                raise ValueError("Credits helper is outside the EXE")
            new_data[pool_start:pool_start + capacity] = payload + b"\x00" * (capacity - len(payload))
            new_data[helper_start:helper_start + len(config["helper_code"])] = config["helper_code"]

            for item in code_writes:
                if item[0] == "relocation":
                    continue
                offset, value = item
                if isinstance(value, int):
                    new_data[offset] = value & 0xFF
                else:
                    new_data[offset:offset + len(value)] = value

            # Ensure all patched FAR-call segment words still occupy the
            # relocation sites already present in the MZ header.
            for group_name in config["group_order"]:
                group = config["groups"][group_name]
                site = int(group["code_site"]) + int(group["relocation_delta"])
                if bytes(new_data[site:site + 2]) != int(config["data_segment"]).to_bytes(2, "little"):
                    raise ValueError(f"Credits helper segment mismatch at {site:#x}")
        except Exception as exc:
            self._credits_set_status(error=str(exc))
            self._credits_input_valid = False
            self._update_save_state()
            return False

        changed = new_data != self.exe_data
        self._credits_input_valid = True
        if changed:
            self.exe_data[:] = new_data
            self._credits_mode = "packed"
            self._credits_packed_names_use_footer_font = True
            self._credits_packed_names_font = None
            self._credits_last_fonts = (main_font, footer_font)
            self._credits_set_status(used=len(payload))
            self._invalidate_diff_preview("credits-change")
            self._update_save_state()
        else:
            self._credits_last_fonts = (main_font, footer_font)
            self._credits_set_status(used=len(payload))
        return True

    def _read_credits_from_exe(self):
        self._credits_mode = None
        self._credits_last_fonts = None
        self._credits_packed_names_use_footer_font = False
        self._credits_packed_names_font = None
        self._credits_input_valid = True
        config = self._credits_config()
        if config is None:
            self._sync_credits_widget()
            return
        try:
            fonts = self._credits_get_font_selections()
            if self._credits_legacy_code_matches(config):
                mode = "legacy"
                groups, footer = self._credits_read_legacy(config, *fonts)
            elif self._credits_packed_code_matches(config):
                mode = "packed"
                groups, footer = self._credits_read_packed(config, *fonts)
            else:
                raise ValueError(self.tr("credits.unsupported"))

            self._credits_loading = True
            for group_name in config["group_order"]:
                for var, text in zip(self._credits_vars[group_name], groups[group_name]):
                    var.set(text)
            self.credits_footer_var.set(footer)
            self.credits_main_font_var.set(self._credits_font_to_combo(fonts[0]))
            self.credits_footer_font_var.set(self._credits_font_to_combo(fonts[1]))
            self._credits_mode = mode
            self._credits_last_fonts = fonts
            names_font = getattr(self, "_credits_packed_names_font", None)
            if names_font is None:
                names_font = (
                    fonts[1] if mode == "packed" and getattr(self, "_credits_packed_names_use_footer_font", False)
                    else fonts[0]
                )
            self._credits_set_status(used=self._credits_measure_loaded(
                groups, footer, *fonts, config, names_font=names_font
            ))
        except Exception as exc:
            self._credits_mode = None
            self._credits_set_status(error=str(exc))
        finally:
            self._credits_loading = False
            self._sync_credits_widget()

    def _credits_measure_loaded(self, groups, footer, main_font, footer_font, config, names_font=None):
        payload, _bases, _footer_base = self._credits_build_payload(
            groups, footer, main_font, footer_font, config, names_font=names_font
        )
        return len(payload)

    def _sync_credits_widget(self):
        if not hasattr(self, "credits_container"):
            return
        config = self._credits_config()
        if config is None:
            self.credits_container.pack_forget()
            state = tk.DISABLED
        else:
            if not self.credits_container.winfo_manager():
                self.credits_container.pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="n", padx=(0, 8), pady=15)
            state = tk.NORMAL if self._credits_mode in ("legacy", "packed") else tk.DISABLED
        combo_state = "readonly" if state == tk.NORMAL else tk.DISABLED
        for combo in (self.credits_main_font_combo, self.credits_footer_font_combo):
            combo.config(state=combo_state)
        for entry in self._credits_entry_widgets:
            entry.config(state=state)
        if state == tk.DISABLED and config is not None:
            if self._credits_mode is None and not self.credits_pool_label.cget("text"):
                self.credits_pool_label.config(text=self.tr("credits.unsupported"), foreground="#C0392B")

    def _build_credits_widgets(self, parent):
        self._credits_vars = {name: [] for name, _label in self._CREDITS_GROUP_LABELS}
        self._credits_entry_widgets = []
        self._credits_loading = False
        self._credits_mode = None
        self._credits_last_fonts = None
        self._credits_input_valid = True

        self.credits_container = ttk.LabelFrame(parent)
        self._reg(self.credits_container, "credits.title")
        head = ttk.Frame(self.credits_container)
        head.pack(fill=tk.X, padx=8, pady=(5, 4))
        self.credits_main_font_label = self._reg(ttk.Label(head), "credits.main_font")
        self.credits_main_font_label.pack(side=tk.LEFT)
        self.credits_main_font_var = tk.StringVar()
        self.credits_main_font_combo = ttk.Combobox(
            head, textvariable=self.credits_main_font_var,
            values=(self.tr("credits.font.flow"), self.tr("credits.font.micro4")),
            state="disabled", width=14, justify=tk.LEFT,
        )
        self.credits_main_font_combo.pack(side=tk.LEFT, padx=(5, 18))
        self.credits_main_font_combo.bind("<<ComboboxSelected>>", self._credits_font_changed)
        self.credits_footer_font_label = self._reg(ttk.Label(head), "credits.footer_font")
        self.credits_footer_font_label.pack(side=tk.LEFT)
        self.credits_footer_font_var = tk.StringVar()
        self.credits_footer_font_combo = ttk.Combobox(
            head, textvariable=self.credits_footer_font_var,
            values=(self.tr("credits.font.flow"), self.tr("credits.font.micro4")),
            state="disabled", width=14, justify=tk.LEFT,
        )
        self.credits_footer_font_combo.pack(side=tk.LEFT, padx=(5, 12))
        self.credits_footer_font_combo.bind("<<ComboboxSelected>>", self._credits_font_changed)
        self.credits_pool_label = ttk.Label(head, anchor=tk.E, font=("Segoe UI", 8, "bold"))
        self.credits_pool_label.pack(side=tk.RIGHT, fill=tk.X, expand=True)

        surface = tk.Frame(self.credits_container, bg="#000000", bd=1, relief=tk.SUNKEN, padx=8, pady=8)
        surface.pack(fill=tk.X, expand=False, padx=8, pady=(0, 8), anchor="n")
        surface.grid_columnconfigure(0, weight=0)
        surface.grid_columnconfigure(1, weight=1)
        self._credits_surface = surface

        def make_entry(parent_frame, var, width, group, index):
            entry = tk.Entry(
                parent_frame, textvariable=var, width=width,
                font=("Consolas", 9), bg="#FFFFFF", fg="#111111",
                insertbackground="#111111", relief=tk.FLAT, bd=1,
                highlightthickness=0,
            )
            entry.bind("<KeyRelease>", self._credits_text_changed)
            entry.bind("<FocusOut>", self._credits_text_changed)
            entry.bind("<<Paste>>", self._credits_text_changed)
            entry.bind("<<Cut>>", self._credits_text_changed)
            entry.grid(row=index, column=0 if group in ("top_labels", "labels") else 1,
                       sticky="ew", padx=(2, 2), pady=2)
            self._credits_entry_widgets.append(entry)
            return entry

        # Top block: three left labels and two right-hand names.
        for group_name, width in (("top_labels", 22), ("top_names", 35)):
            count = int(self._credits_config_for_build()["groups"][group_name]["count"])
            for index in range(count):
                var = tk.StringVar()
                self._credits_vars[group_name].append(var)
                make_entry(surface, var, width, group_name, index)

        separator_top = tk.Frame(surface, bg="#777777", height=2)
        separator_top.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(9, 7))

        # Bottom block: six labels and seven names, with independent row counts.
        for group_name, width in (("labels", 22), ("names", 48)):
            count = int(self._credits_config_for_build()["groups"][group_name]["count"])
            for index in range(count):
                var = tk.StringVar()
                self._credits_vars[group_name].append(var)
                entry = tk.Entry(
                    surface, textvariable=var, width=width,
                    font=("Consolas", 9), bg="#FFFFFF", fg="#111111",
                    insertbackground="#111111", relief=tk.FLAT, bd=1,
                    highlightthickness=0,
                )
                entry.bind("<KeyRelease>", self._credits_text_changed)
                entry.bind("<FocusOut>", self._credits_text_changed)
                entry.bind("<<Paste>>", self._credits_text_changed)
                entry.bind("<<Cut>>", self._credits_text_changed)
                entry.grid(row=4 + index, column=0 if group_name == "labels" else 1,
                           sticky="ew", padx=2, pady=2)
                self._credits_entry_widgets.append(entry)

        separator_footer = tk.Frame(surface, bg="#777777", height=2)
        separator_footer.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(9, 7))
        self.credits_footer_var = tk.StringVar()
        self.credits_footer_entry = tk.Entry(
            surface, textvariable=self.credits_footer_var, width=84,
            font=("Consolas", 9), bg="#FFFFFF", fg="#111111",
            insertbackground="#111111", relief=tk.FLAT, bd=1,
            highlightthickness=0,
        )
        self.credits_footer_entry.bind("<KeyRelease>", self._credits_text_changed)
        self.credits_footer_entry.bind("<FocusOut>", self._credits_text_changed)
        self.credits_footer_entry.bind("<<Paste>>", self._credits_text_changed)
        self.credits_footer_entry.bind("<<Cut>>", self._credits_text_changed)
        self.credits_footer_entry.grid(row=12, column=0, columnspan=2, sticky="ew", padx=2, pady=2)
        self._credits_entry_widgets.append(self.credits_footer_entry)
        self.credits_container.pack_forget()

    def _credits_config_for_build(self):
        # The widgets are constructed before an EXE is selected; counts are
        # fixed by this editor's supported BMP Professional layout.
        return {
            "groups": {
                "top_labels": {"count": 3}, "top_names": {"count": 2},
                "labels": {"count": 7}, "names": {"count": 7},
            }
        }


class ExeSettingsMixin(_CreditsMixin, _YearMixin, _MoneyMixin, _RegionMixin, _PointsMixin, _SustMixin, _20TeamsMixin, _GoalFramesMixin, _TrainingCharsMixin, _WdlMixin, _MatchFlagMixin):
    pass


__all__ = ["ExeSettingsMixin"]
