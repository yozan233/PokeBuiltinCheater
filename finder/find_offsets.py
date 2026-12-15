#!/usr/bin/env python3
"""Find candidate PokeBuiltinCheater symbols in a supplied GBA ROM.

The output is an audit report, not a replacement for rom_offsets.json. No ROM
bytes are changed. Rules trace signatures, pointers and native function behavior;
unsupported rules remain visibly unresolved.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from emulator import ThumbEmulator
from thumb import NotFound, ROM_BASE, Rom
from schema import VALUE_LIMITS, VALUE_SYMBOLS
from tre3 import identify, find_tre3, validate_layout


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "rom_offsets.json"
RESULT_DIR = Path(__file__).resolve().parent / "result"

MANUAL = {
    "ABILITY_NAME_LENGTH": "特性名称长度，尚无对应查找规则",
    "POCKET_KEY_ITEMS": "道具口袋编号，尚无对应查找规则",
    "ITEM_USE_FIELD": "道具使用字段编号，尚无对应查找规则",
    "NEW_GAME_ITEM": "默认替换道具编号，需按目标选择",
    "SPECIES_TABLE_COUNT": "种族表物理槽数，需独立核对表尾和保留槽",
    "MOVE_TABLE_COUNT": "招式表物理槽数，需独立核对表尾和保留槽",
    "gText_MenuExitPtr": "菜单退出文本指针，尚无对应查找规则",
    "StartMenuExitCallbackPtr": "菜单退出回调指针，尚无对应查找规则",
    "ItemUseOutOfBattle_Potion_Type": "道具记录布局，尚无启用的查找规则",
    "ItemUseOutOfBattle_Potion_Ptr": "道具记录布局，尚无启用的查找规则",
    "ItemUseOutOfBattle_Wristband_Type": "道具记录布局，尚无启用的查找规则",
    "ItemUseOutOfBattle_Wristband_Ptr": "道具记录布局，尚无启用的查找规则",
    "CreateMonIconSprite": "尚无对应查找规则",
}

class Finder:
    def __init__(self, rom: Rom, layout: str = "legacy"):
        self.rom = rom
        self.layout = layout
        self.evidence: dict = {}
        self.values: dict[str, int] = {}
        self.sources: dict[str, str] = {}
        self.sites: dict[str, int] = {}
        self.failures: dict[str, str] = {}
        self.attempted: set[str] = set()
        self.conflicts: dict[str, str] = {}

    def need(self, name: str) -> int:
        if name not in self.values:
            detail = self.failures.get(name)
            raise NotFound(f"依赖项 {name} 未定位" + (f"：{detail}" if detail else ""))
        return self.values[name]

    def site_after(self, name: str) -> int:
        self.need(name)
        if name not in self.sites:
            raise NotFound(f"{name} 的指令位置未定位")
        return self.sites[name] + 4

    def put(self, name: str, value: int, source: str, site: int = -1) -> None:
        if value < 0 or (value == 0 and VALUE_LIMITS.get(name, (1, 1))[0] != 0):
            raise NotFound(f"{name} 的结果不在允许范围：{value}")
        if name in self.conflicts:
            raise NotFound(f"{name} 存在相互冲突的候选地址")
        old = self.values.get(name)
        if old is not None and old != value:
            self.conflicts[name] = f"候选地址 {old:#x} 与 {value:#x} 不一致"
            del self.values[name]
            self.sites.pop(name, None)
            raise NotFound(f"{name} 存在相互冲突的候选地址")
        self.values[name] = value
        self.sources[name] = source
        if site >= 0:
            self.sites[name] = site

    def try_rule(self, name: str, rule) -> None:
        self.attempted.add(name)
        try:
            rule()
        except (NotFound, ValueError) as exc:
            self.failures.setdefault(name, str(exc))

    def signature(self, name: str, pattern: str) -> None:
        self.try_rule(name, lambda: self.put(name, self.rom.pattern(pattern), f"pattern {pattern}"))

    def ptr(self, name: str, target: str, thumb: bool = False) -> None:
        def find():
            value = self.need(target) + int(thumb)
            self.put(name, self.rom.unique_ref(value), f"pointer to {target}")
        self.try_rule(name, find)

    def head(self, name: str, anchor: str) -> None:
        self.try_rule(name, lambda: self.put(
            name, self.rom.function_before(self.need(anchor)), f"preceding function at {anchor}"
        ))

    def next(self, name: str, source: str, number: int = 1) -> None:
        self.try_rule(name, lambda: self.put(
            name, self.rom.next_function(self.need(source), number),
            f"next function {number} after {source}"
        ))

    def call(self, name: str, source: str, number: int = 1, after: bool = False) -> None:
        def find():
            start = self.site_after(source) if after else self.need(source)
            ref = self.rom.call(start, number)
            self.put(name, ref.value, f"call {number} {'after' if after else 'in'} {source}", ref.site)
        self.try_rule(name, find)

    def literal(self, name: str, source: str, kind: str, after: bool = False) -> None:
        def find():
            start = self.site_after(source) if after else self.need(source)
            ref = self.rom.literal(start, kind)
            self.put(name, ref.value, f"{kind} literal in {source}", ref.site)
            if kind == "rom":
                self.put(name + "Ptr", ref.literal, f"literal slot for {name}")
        self.try_rule(name, find)

    def callback(self, name: str, source: str, after: bool = False) -> None:
        def find():
            start = self.site_after(source) if after else self.need(source)
            ref = self.rom.callback(start)
            self.put(name, ref.value, f"Thumb callback in {source}", ref.site)
        self.try_rule(name, find)

    def ram_except(self, name: str, source: str, excluded: tuple[str, ...]) -> None:
        def find():
            forbidden = {self.need(other) for other in excluded}
            start = self.need(source)
            for pos, instruction, value, _ in self.rom.instructions(start):
                if instruction == "ldr" and 0x02000000 < value < 0x04000000:
                    if value not in forbidden:
                        self.put(name, value, f"RAM literal in {source} excluding {excluded}", pos)
                        return
            raise NotFound(f"在 {source} 中未找到不同的 RAM 常量地址")
        self.try_rule(name, find)

    def call_except(self, name: str, source: str, excluded: str) -> None:
        def find():
            forbidden = self.need(excluded)
            for pos, instruction, value, _ in self.rom.instructions(self.need(source)):
                if instruction == "bl" and self.rom.valid(value, 2) and value != forbidden:
                    self.put(name, value, f"call in {source} excluding {excluded}", pos)
                    return
            raise NotFound(f"在 {source} 中未找到不同的函数调用")
        self.try_rule(name, find)

    def call_after_match(self, name: str, source: str, match: str) -> None:
        def find():
            expected = self.need(match)
            seen = False
            for pos, instruction, value, _ in self.rom.instructions(self.need(source)):
                if instruction != "bl" or not self.rom.valid(value, 2):
                    continue
                if seen and value != expected:
                    self.put(name, value, f"call after {match} in {source}", pos)
                    return
                if value == expected:
                    seen = True
            raise NotFound(f"在 {source} 调用 {match} 后未找到不同的函数调用")
        self.try_rule(name, find)

    def table(self, name: str, table: str, index: int) -> None:
        def find():
            value = self.rom.pointer_at(self.need(table) + index * 4, thumb=True)
            self.put(name, value, f"{table}[{index:#x}]")
        self.try_rule(name, find)

    def copy(self, name: str, source: str, adjustment: int = 0) -> None:
        self.try_rule(name, lambda: self.put(
            name, self.need(source) + adjustment, f"{source} {adjustment:+#x}"
        ))

    def find(self) -> None:
        if self.layout == "tre3":
            find_tre3(self)
            return
        r = self.rom

        def nature_name_pointers():
            # Encodings from charmap.txt; the strings can have alignment padding.
            name_pairs = (
                ("勤奋/怕寂寞", bytes.fromhex("0AF303DFFF"), bytes.fromhex("0A1F05B009A5FF")),
                ("HARDY/LONELY", bytes.fromhex("C2BBCCBED3FF"), bytes.fromhex("C6C9C8BFC6D3FF")),
                ("努力/孤独", bytes.fromhex("0A090879FF"), bytes.fromhex("048A0365FF")),
            )
            tables = {}
            for label, hardy_bytes, lonely_bytes in name_pairs:
                start = 0
                while (hardy := r.data.find(hardy_bytes, start)) >= 0:
                    start = hardy + 1
                    for padding in range(4):
                        lonely = hardy + len(hardy_bytes) + padding
                        if (r.data[hardy + len(hardy_bytes) : lonely] != b"\x00" * padding
                                or r.data[lonely : lonely + len(lonely_bytes)] != lonely_bytes):
                            continue
                        for table in r.refs(hardy):
                            if (table % 4 == 0 and r.valid(table, 8)
                                    and r.u32(table + 4) == ROM_BASE + lonely):
                                tables[table] = (label, hardy, lonely)
            if len(tables) != 1:
                raise NotFound(f"性质名称表有 {len(tables)} 个候选（支持三组名称）")
            table, (label, hardy, lonely) = next(iter(tables.items()))
            references = [reference for reference in r.refs(table) if reference % 4 == 0]
            if not references:
                raise NotFound("未找到指向性质名称表的指针")
            self.put("gNatureNamePointersPtr", references[0],
                     f"first of {len(references)} pointers to gNatureNamePointers {table:#x}; "
                     f"{label}: Hardy {hardy:#x}, Lonely {lonely:#x}")
        self.try_rule("gNatureNamePointersPtr", nature_name_pointers)

        def menu_exit_callback():
            anchor = r.pattern("0001010A040F08000001010C040F0800")
            for index in range(100):
                menu_items = anchor + 0x10 + index * 8
                if not r.valid(menu_items, 8):
                    break
                try:
                    r.pointer_at(menu_items)
                    callback = r.pointer_at(menu_items + 4, thumb=True)
                    if not any(
                        r.valid(callback + delta, 2)
                        and r.u16(callback + delta) & 0xFF00 == 0xB500
                        for delta in (0, 2)
                    ):
                        continue
                    exit_callback = r.pointer_at(menu_items + 0x3C, thumb=True)
                    self.put("StartMenuExitCallback", exit_callback,
                             f"menu table {menu_items:#x} exit callback slot +0x3c")
                    return
                except NotFound:
                    continue
            raise NotFound("菜单表或退出回调指针未找到")
        self.try_rule("StartMenuExitCallback", menu_exit_callback)

        self.signature("sDiplomaWinTemplates", "00050214100F0100FF")
        self.ptr("sDiplomaWinTemplatesPtr", "sDiplomaWinTemplates")
        self.head("InitDiplomaWindow", "sDiplomaWinTemplatesPtr")
        for name, number in (
            ("InitWindows", 1), ("DeactivateAllTextPrinters", 2),
            ("LoadPalette", 3), ("FillWindowPixelBuffer", 4), ("PutWindowTilemap", 5),
        ):
            self.call(name, "InitDiplomaWindow", number)
        self.literal("gPlttBufferUnfaded", "LoadPalette", "ram")
        self.copy("gPlttBufferFaded", "gPlttBufferUnfaded", 0x400)

        self.signature("sElevatorTripLength", "08101820262E343839")
        self.ptr("sElevatorTripLengthPtr", "sElevatorTripLength")
        self.head("MoveElevator", "sElevatorTripLengthPtr")
        self.call("CreateTask", "MoveElevator", 1)
        self.call("PlaySE", "MoveElevator", 4)

        self.signature("sDiplomaBgTemplates", "F401000061120000")
        self.ptr("sDiplomaBgTemplatesPtr", "sDiplomaBgTemplates")
        self.head("InitDiplomaBg", "sDiplomaBgTemplatesPtr")
        for name, number in (
            ("InitBgsFromTemplates", 2), ("SetBgTilemapBuffer", 3),
            ("SetGpuReg", 4), ("ShowBg", 5),
        ):
            self.call(name, "InitDiplomaBg", number)

        self.signature("sHelpBarWindowTemplate", "0001161002003600FF00000000000000")
        self.ptr("sHelpBarWindowTemplatePtr", "sHelpBarWindowTemplate")
        self.head("InitHelpBar", "sHelpBarWindowTemplatePtr")
        self.call("DrawHelpBar", "InitHelpBar", 3)
        self.call("FillWindowPixelRect", "DrawHelpBar", 2)
        self.next("PrintHelpBarText", "InitHelpBar")
        self.call("AddTextPrinterParameterized3", "PrintHelpBarText", 3)

        self.signature("sClearSaveTextWindow", "00030F1A040F0B00FF00000000000000")
        self.ptr("sClearSaveTextWindowPtr", "sClearSaveTextWindow")
        self.head("InitClearSaveDataScreenWindows", "sClearSaveTextWindowPtr")
        self.call("LoadWindowGfx", "InitClearSaveDataScreenWindows", 4)
        self.literal("sWindowFrames", "LoadWindowGfx", "rom")
        self.call("LoadBgTiles", "LoadWindowGfx", 2)

        self.signature("sMonIconOamData", "00000080000400000000060001000600FEFF00000000080001000800FEFF")
        def create_mon_icon():
            oam = self.need("sMonIconOamData")
            references = [(reference, r.function_before(reference)) for reference in r.refs(oam)]
            candidates = []
            for reference, function in references:
                try:
                    icon_ptr = r.call(function).value
                    icon_tiles = r.call(icon_ptr, 2).value
                    if any(other != function and r.call(other).value == icon_tiles
                           for _, other in references):
                        candidates.append((reference, function))
                except NotFound:
                    continue
            if len(candidates) != 1:
                raise NotFound(f"图标创建函数调用链得到 {len(candidates)} 个候选")
            reference, function = candidates[0]
            self.put("sMonIconOamDataPtr", reference, "OAM 引用所在的 CreateMonIcon")
            self.put("CreateMonIcon", function, "GetMonIconPtr 调用 GetMonIconTiles 的函数")
        self.try_rule("CreateMonIcon", create_mon_icon)
        self.call("GetMonIconPtr", "CreateMonIcon")
        def sprite_cb_mon_icon():
            calls = [value for _, kind, value, _ in r.instructions(self.need("CreateMonIcon"))
                     if kind == "bl" and r.valid(value, 2)]
            if len(calls) < 3 or calls[0] != self.need("GetMonIconPtr"):
                raise NotFound("CreateMonIcon 的调用序列不完整")
            update = calls[-1]
            candidates = []
            for function in range(max(0, update - 0x400) & ~1, update, 2):
                if r.u16(function) & 0xFF00 != 0xB500:
                    continue
                try:
                    instructions = list(r.instructions(function))
                except NotFound:
                    continue
                calls = [value for _, kind, value, _ in instructions if kind == "bl"]
                if (instructions[-1][0] < update
                        and instructions[-1][0] - function <= 0x30
                        and calls == [update]):
                    candidates.append(function)
            if len(candidates) != 1:
                raise NotFound(f"UpdateMonIconFrame 附近有 {len(candidates)} 个单次调用回调候选")
            self.put("SpriteCB_MonIcon", candidates[0],
                     "UpdateMonIconFrame 附近仅调用该函数的回调")
        self.try_rule("SpriteCB_MonIcon", sprite_cb_mon_icon)

        self.call("GetMonIconTiles", "GetMonIconPtr", 2)
        self.literal("gMonIconTable", "GetMonIconTiles", "rom")
        self.next("TryLoadAllMonIconPalettesAtOffset", "GetMonIconTiles")
        self.literal("gMonIconPaletteTable", "TryLoadAllMonIconPalettesAtOffset", "rom")
        self.next("GetValidMonIconPalIndex", "TryLoadAllMonIconPalettesAtOffset")
        self.literal("gMonIconPaletteIndices", "GetValidMonIconPalIndex", "rom")

        self.signature("sWindowTemplate_MainMenu", "000101110A0F010000000500FFFF000004000500FFFF")
        self.ptr("sWindowTemplate_MainMenuPtr", "sWindowTemplate_MainMenu")
        self.next("CB2_ExitPokeStorage", "sWindowTemplate_MainMenuPtr")
        self.call("GetCurrentBoxOption", "CB2_ExitPokeStorage")
        self.next("InitCursorItemIcon", "GetCurrentBoxOption")
        self.call("InitItemIconInCursor", "InitCursorItemIcon", 6)
        self.call("GetItemIconPic", "InitItemIconInCursor")
        self.call("GetItemIconPicOrPalette", "GetItemIconPic")
        self.literal("gItemIconTable", "GetItemIconPicOrPalette", "rom")

        self.signature("sSpriteTemplate_EggShard", "A05B31D4??????pp??????pp00000000??????pp??????pp8807000081220000")
        self.try_rule("SpriteCB_EggShard", lambda: self.put(
            "SpriteCB_EggShard", r.pointer_at(self.need("sSpriteTemplate_EggShard") + 20, thumb=True),
            "sSpriteTemplate_EggShard callback"
        ))
        self.call("DestroySprite", "SpriteCB_EggShard")

        def collision():
            for pattern, delta in (
                ("090A0B0C0D000000fn????pp", -0x18),
                ("0A0B0C0D0E000000fn????pp", -0x18),
                ("6469656A666B676C6F70686D898ABFC0", -0x50),
            ):
                try:
                    anchor = r.pattern(pattern)
                    if not r.valid(anchor + delta, 4):
                        continue
                    value = r.pointer_at(anchor + delta, thumb=True)
                    self.put("PlayerNotOnBikeMoving", value, f"pattern {pattern} pointer {delta:+#x}")
                    return
                except NotFound:
                    pass
            raise NotFound("杂技自行车和劲敌图像特征未找到或存在多个匹配")
        self.try_rule("PlayerNotOnBikeMoving", collision)
        self.call("CheckForPlayerAvatarCollision", "PlayerNotOnBikeMoving")

        def through_wall_hook_offset():
            start = self.need("PlayerNotOnBikeMoving")
            ref = r.call(start)
            if ref.value != self.need("CheckForPlayerAvatarCollision") or r.u16(ref.site) != 0xF000:
                raise NotFound("碰撞调用位置或 BL 编码与挂钩指令不符")
            site = ref.site
            if (r.u16(site - 2) == 0x0018 and r.u16(site + 4) == 0x0003
                    and r.u16(site + 6) == 0x7023 and r.u16(site + 8) == 0x197B
                    and r.u16(site + 10) == 0x781B):
                hook = site + 1  # Legacy layout: preserve the BL low byte as movs r0, r0.
            elif (r.u16(site - 2) == 0x1C28 and r.u16(site + 4) == 0x0600
                  and r.u16(site + 6) == 0x0E04 and r.u16(site + 8) == 0x2C00):
                hook = site - 1  # BPEEX1: preserve the preceding adds r0, r5, #0.
            else:
                raise NotFound("碰撞调用周围指令不匹配已支持的穿墙挂钩布局")
            self.put("THROUGH_WALL_HOOK_OFFSET", hook - start,
                     f"PlayerNotOnBikeMoving 碰撞调用 {site:#x} 的挂钩位置")
        self.try_rule("THROUGH_WALL_HOOK_OFFSET", through_wall_hook_offset)

        def specials():
            elevator = self.need("MoveElevator")
            refs = r.refs(elevator + 1)
            if len(refs) != 1 or refs[0] < 0x114 * 4:
                raise NotFound(f"MoveElevator 的 Thumb 指针有 {len(refs)} 处引用，无法唯一定位")
            base = refs[0] - 0x114 * 4
            if r.pointer_at(base, thumb=True) <= 0:
                raise NotFound("gSpecials 的首个表项无效")
            self.put("gSpecials", base, "MoveElevator special 0x114 table")
        self.try_rule("gSpecials", specials)
        if "gSpecials" not in self.values:
            self.signature("HealPlayerParty", "F0B557464E464546E0B481B000208046")
            self.ptr("gSpecials", "HealPlayerParty", thumb=True)
        else:
            self.table("HealPlayerParty", "gSpecials", 0)

        for name, index in (
            ("Special_ShowDiploma", 0x10B), ("StartWallClock", 0x9D),
            ("SetPacifidlogTMReceivedDay", 0x14F),
            ("ObjectEventInteractionGetBerryName", 0x2D),
            ("BufferTMHMMoveName", 0x19E), ("BufferMonNickname", 0x7F),
            ("IsMonOTIDNotPlayers", 0x80),
            ("GetSecretBaseNearbyMapName", 0x119),
            ("GenerateContestRand", 0x156),
            ("PrintPlayerBerryPowderAmount", 0x1D3),
            ("EnableNationalPokedex", 0x1F3),
            ("ObjectEventInteractionPickBerryTree", 0x31),
            ("ShowWirelessCommunicationScreen", 0x1A3),
            ("ShowDaycareLevelMenu", 0xC0),
            ("TryPutNameRaterShowOnTheAir", 0x7E),
            ("CallSlateportTentFunction", 0xF7),
            ("CreateEnemyEventMon", 0x1E2),
            ("ChangePokemonNickname", 0xA1), ("ScriptHatchMon", 0xC4),
            ("ResetHealLocationFromDewford", 0x208),
            ("SwapRegisteredBike", 0x85), ("ShowNatureGirlMessage", 0x1C6),
            ("ShowContestEntryMonPic", 0x142),
        ):
            self.table(name, "gSpecials", index)

        def battle_text_buffer_expander():
            nature = r.call(self.need("ShowNatureGirlMessage")).value
            string_copy = self.need("StringCopy")
            string_var1 = self.need("gStringVar1")
            candidates = []
            for function in range(max(0, nature - 0x2000), nature, 2):
                if r.u16(function) & 0xFF00 != 0xB500:
                    continue
                try:
                    calls = [target for _, kind, target, _ in r.instructions(function)
                             if kind == "bl" and r.valid(target, 2)]
                    if len(calls) >= 3 and calls[:2] == [string_copy, string_copy]:
                        candidates.append(function)
                except NotFound:
                    continue
            if len(candidates) != 1:
                raise NotFound(f"状态提升消息函数得到 {len(candidates)} 个候选")

            buffers = set()
            wrapper = None
            copied = False
            emulator = ThumbEmulator(r)

            def observe_message(cpu):
                nonlocal wrapper, copied
                site = cpu.registers[15] - ROM_BASE
                if r.valid(site, 4) and r.u16(site) & 0xF800 == 0xF000:
                    target = r.call(site).value
                    r0 = cpu.registers[0]
                    if target == string_copy:
                        if 0x02000000 <= r0 < 0x04000000:
                            buffers.add(r0)
                        copied = True
                    elif copied and 0x08000000 < r0 < 0x0E000000:
                        wrapper = target
                        return False
                    cpu.registers[14] = (cpu.registers[15] + 4) | 1
                    cpu.registers[0] = 0
                    cpu.registers[15] += 4
                return True

            emulator.run(candidates[0], 1000, observe_message)
            if wrapper is None or not buffers:
                raise NotFound("模拟状态提升消息时未找到战斗文本函数或缓冲区")
            main = r.call(wrapper).value

            emulator = ThumbEmulator(r)
            source, destination = 0x0203F000, 0x0203F100
            emulator.write_bytes(source, b"\xFD\x00\xFF")
            for buffer in buffers:
                emulator.write_u8(buffer, 0xFD)
            emulator.registers[0] = source
            emulator.registers[1] = destination
            found = None

            def observe_expansion(cpu):
                nonlocal found
                site = cpu.registers[15] - ROM_BASE
                if r.valid(site, 4) and r.u16(site) & 0xF800 == 0xF000:
                    target = r.call(site).value
                    r0, r1 = cpu.registers[:2]
                    if r1 == string_var1 and 0x02000000 < r0 < 0x04000000:
                        found = (target, site)
                        return False
                    cpu.registers[14] = (cpu.registers[15] + 4) | 1
                    cpu.registers[0] = 0
                    cpu.registers[15] += 4
                return True

            emulator.run(main, 1000, observe_expansion)
            if found is None:
                raise NotFound("模拟战斗文本时未观察到以 gStringVar1 为目标的调用")
            self.put("ExpandBattleTextBuffPlaceholders", found[0],
                     "emulated battle text call with gStringVar1 destination", found[1])
        def mon_pic_tables():
            contest = self.need("ShowContestEntryMonPic")
            third_call = r.call(contest, 3)
            front = r.literal(third_call.site + 4, "rom")
            front_data = r.pointer_at(front.value)
            if r.data[front_data] != 0x10:
                raise NotFound("正面图表首项不是 LZ77 图像")

            def palette_kind(table: int) -> str | None:
                try:
                    tags = []
                    for index in range(3):
                        entry = table + index * 8
                        data = r.pointer_at(entry)
                        if r.data[data:data + 4] != b"\x10\x20\x00\x00":
                            return None
                        tags.append(r.u32(entry + 4))
                except NotFound:
                    return None
                if tags == [0, 1, 2]:
                    return "normal"
                if tags == [0x1388, 0x1389, 0x138A]:
                    return "shiny"
                return None

            helpers = {target for _, kind, target, _ in r.instructions(contest)
                       if kind == "bl" and r.valid(target, 2)}
            candidates = set()
            for helper in helpers:
                try:
                    tables = {}
                    for _, kind, value, literal in r.instructions(helper):
                        if kind != "ldr" or not 0x08000000 < value < 0x0A000000:
                            continue
                        table = r.offset(value)
                        palette = palette_kind(table)
                        if palette:
                            tables.setdefault(palette, set()).add((table, literal))
                    if len(tables.get("normal", ())) == len(tables.get("shiny", ())) == 1:
                        normal = next(iter(tables["normal"]))
                        shiny = next(iter(tables["shiny"]))
                        candidates.add((helper, normal, shiny))
                except NotFound:
                    continue
            if len(candidates) != 1:
                raise NotFound(f"比赛展示函数中的普通和闪光调色板表得到 {len(candidates)} 个候选")
            helper, normal, shiny = candidates.pop()
            self.put("gMonFrontPicTablePtr", front.literal,
                     "front pic table literal after third contest call")
            self.put("gMonShinyPaletteTablePtr", shiny[1],
                     f"validated shiny palette table in contest callee {helper:#x}")
            self.put("gMonPaletteTablePtr", normal[1],
                     f"validated normal palette table in contest callee {helper:#x}")
        self.try_rule("gMonFrontPicTablePtr", mon_pic_tables)

        self.call("SetMainCallback2", "Special_ShowDiploma")
        self.callback("CB2_ShowDiploma", "Special_ShowDiploma")
        self.call("SetVBlankCallback", "CB2_ShowDiploma")
        self.call("ResetSpriteData", "SetVBlankCallback", 16, after=True)
        self.call("ResetPaletteFade", "ResetSpriteData", after=True)
        self.call("FreeAllSpritePalettes", "ResetPaletteFade", after=True)
        self.literal("sDiplomaPalettes", "FreeAllSpritePalettes", "rom", after=True)
        self.call("Alloc", "FreeAllSpritePalettes", 2, after=True)
        self.call("ResetTempTileDataBuffers", "Alloc", 3, after=True)
        self.literal("sDiplomaTiles", "ResetTempTileDataBuffers", "rom", after=True)
        self.call("DecompressAndCopyTileDataToVram", "ResetTempTileDataBuffers", after=True)
        self.call("FreeTempTileDataBuffersIfPossible", "DecompressAndCopyTileDataToVram", after=True)
        self.literal("sDiplomaTilemap", "FreeTempTileDataBuffersIfPossible", "rom", after=True)
        self.call("CopyBgTilemapBufferToVram", "FreeTempTileDataBuffersIfPossible", 2, after=True)
        self.call("DisplayDiplomaText", "CopyBgTilemapBufferToVram", after=True)
        self.call("BeginNormalPaletteFade", "DisplayDiplomaText", 2, after=True)
        self.call("EnableInterrupts", "BeginNormalPaletteFade", after=True)
        self.callback("VBlankCB_SelectScreen", "EnableInterrupts", after=True)
        self.call("SetVBlankCallback", "EnableInterrupts", after=True)
        self.callback("MainCB2", "SetVBlankCallback", after=True)
        self.call("SetMainCallback2", "SetVBlankCallback", after=True)
        self.callback("Task_DiplomaFadeIn", "SetMainCallback2", after=True)
        self.call("HasAllMons", "DisplayDiplomaText")
        self.literal("gStringVar1", "HasAllMons", "ram", after=True)
        self.call("StringCopy", "gStringVar1", after=True)
        self.try_rule("ExpandBattleTextBuffPlaceholders", battle_text_buffer_expander)
        self.call("GetSetPokedexFlag", "HasAllMons")
        self.literal("gPaletteFade", "Task_DiplomaFadeIn", "ram")
        self.literal("gTasks", "gPaletteFade", "ram", after=True)
        self.callback("Task_DiplomaWaitForKeyPress", "gPaletteFade", after=True)
        self.literal("gMain", "Task_DiplomaWaitForKeyPress", "ram")
        self.callback("Task_DiplomaFadeOut", "Task_DiplomaWaitForKeyPress")
        self.call("Free", "Task_DiplomaFadeOut")
        self.call("FreeAllWindowBuffers", "Free", after=True)
        self.call("DestroyTask", "FreeAllWindowBuffers", after=True)
        self.callback("CB2_ReturnToFieldContinueScript", "DestroyTask", after=True)
        def through_wall():
            self.need("CheckForPlayerAvatarCollision")
            self.put("throughWallFlag", self.need("gStringVar1") - 1,
                     "gStringVar1 - 1; requires collision function")
        self.try_rule("throughWallFlag", through_wall)

        self.callback("CB2_StartWallClock", "StartWallClock")
        self.call("LoadWallClockGraphics", "CB2_StartWallClock")
        self.call("CreateSprite", "CB2_StartWallClock", 4)
        self.literal("gSprites", "CreateSprite", "ram", after=True)
        self.call("AddTextPrinterParameterized", "CB2_StartWallClock", 9)
        self.call("ChangeBgX", "LoadWallClockGraphics", 7)
        self.call("ChangeBgY", "LoadWallClockGraphics", 8)

        self.literal("gLocalTime", "SetPacifidlogTMReceivedDay", "ram")
        self.call("VarSet", "SetPacifidlogTMReceivedDay")
        self.call("GetBerryTypeByBerryTreeId", "ObjectEventInteractionGetBerryName", 2)
        self.literal("gSaveBlock1Ptr", "GetBerryTypeByBerryTreeId", "ram")
        self.call("GetBerryNameByBerryType", "ObjectEventInteractionGetBerryName", 3)
        self.call("memcpy", "GetBerryNameByBerryType", 2)
        self.literal("gSpecialVar_0x8004", "BufferTMHMMoveName", "ram")
        self.literal("gMoveNames", "BufferTMHMMoveName", "rom")
        self.ram_except("gPlayerParty", "BufferMonNickname", ("gStringVar1", "gSpecialVar_0x8004"))
        self.ram_except("gPlayerPartyCount", "HealPlayerParty", ("gPlayerParty",))

        def mon_data_size():
            heal = self.need("HealPlayerParty")
            party = self.need("gPlayerParty")
            candidates = {}
            for site, kind, value, _ in r.instructions(heal):
                if kind != "ldr" or value != party or not r.valid(site + 12, 2):
                    continue
                load_reg = (r.u16(site) >> 8) & 7
                if site >= heal + 4:
                    immediate, multiply = r.u16(site - 4), r.u16(site - 2)
                    add = r.u16(site + 2)
                    index_reg = multiply & 7
                    if (immediate & 0xF800 == 0x2000 and multiply & 0xFFC0 == 0x4340
                            and (immediate >> 8) & 7 == index_reg
                            and add & 0xFE00 == 0x1800
                            and {(add >> 3) & 7, (add >> 6) & 7} == {index_reg, load_reg}):
                        if immediate & 0xFF:
                            candidates[immediate & 0xFF] = site
                if site >= heal + 8:
                    move, shift, add, final_shift = (r.u16(site - delta) for delta in (8, 6, 4, 2))
                    temp, index = move & 7, (move >> 3) & 7
                    if (move & 0xFFC0 == 0 and shift & 0xF800 == 0
                            and (shift >> 3) & 7 == temp and shift & 7 == temp
                            and add & 0xFE00 == 0x1800 and add & 7 == temp
                            and {(add >> 3) & 7, (add >> 6) & 7} == {temp, index}
                            and final_shift & 0xF800 == 0
                            and (final_shift >> 3) & 7 == temp and final_shift & 7 == temp
                            and r.u16(site + 2) & 0xFE00 == 0x1800
                            and {(r.u16(site + 2) >> 3) & 7,
                                 (r.u16(site + 2) >> 6) & 7} == {temp, load_reg}):
                        size = ((1 << ((shift >> 6) & 31)) + 1) << ((final_shift >> 6) & 31)
                        if 0 < size <= 0xFF:
                            candidates[size] = site
                if (r.u16(site + 2) == 0x468A and r.u16(site + 4) == 0x466E
                        and r.u16(site + 6) & 0xFF00 == 0x2000
                        and r.u16(site + 8) == 0x4644 and r.u16(site + 10) == 0x4344
                        and r.u16(site + 12) == 0x4454):
                    if r.u16(site + 6) & 0xFF:
                        candidates[r.u16(site + 6) & 0xFF] = site
            if len(candidates) != 1:
                raise NotFound(f"HealPlayerParty 中得到 {len(candidates)} 种队伍成员跨度")
            size, site = next(iter(candidates.items()))
            self.put("MON_DATA_SIZE", size,
                     f"HealPlayerParty 中 gPlayerParty 索引跨度，指针调用 {site:#x}")
        self.try_rule("MON_DATA_SIZE", mon_data_size)
        self.call("GetMonData", "BufferMonNickname")
        self.call_except("GetPlayerIDAsU32", "IsMonOTIDNotPlayers", "GetMonData")
        self.call("VarGet", "GetSecretBaseNearbyMapName")
        self.call("GetMapName", "VarGet", after=True)
        self.call("Random", "GenerateContestRand")
        self.call("umodsi3", "Random", after=True)
        self.call("PrintBerryPowderAmount", "PrintPlayerBerryPowderAmount", 2)
        self.call("ConvertIntToDecimalStringN", "PrintBerryPowderAmount")
        self.next("ConvertIntToHexStringN", "ConvertIntToDecimalStringN", 2)
        self.call("udivsi3", "ConvertIntToDecimalStringN")
        self.next("DrawPlayerPowderAmount", "PrintBerryPowderAmount")
        self.call("DrawStdFrameWithCustomTileAndPalette", "DrawPlayerPowderAmount")
        self.call("AddBagItem", "ObjectEventInteractionPickBerryTree", 5)
        self.callback("CB2_InitWirelessCommunicationScreen", "ShowWirelessCommunicationScreen")
        self.call("AllocZeroed", "CB2_InitWirelessCommunicationScreen", 2)
        self.call("CopyToBgTilemapBuffer", "CB2_InitWirelessCommunicationScreen", 11)
        self.call("AddWindow", "ShowDaycareLevelMenu")
        self.call("StringCompare", "TryPutNameRaterShowOnTheAir", 2)
        self.literal("sSlateportTentFuncs", "CallSlateportTentFunction", "rom")
        self.table("SelectInitialRentalMons", "sSlateportTentFuncs", 6)
        self.call("ZeroPlayerPartyMons", "SelectInitialRentalMons")
        self.call("ZeroMonData", "ZeroPlayerPartyMons")
        def adjacent_mon_functions():
            checksum = r.next_function(self.need("CreateEnemyEventMon"))
            stats = r.next_function(checksum)
            if r.call(stats).value != self.need("GetMonData"):
                raise NotFound("相邻候选函数未调用 GetMonData，无法确认宝可梦能力计算函数")
            self.put("CalculateBoxMonChecksum", checksum,
                     "next function after CreateEnemyEventMon; following stats call GetMonData")
            self.put("CalculateMonStats", stats,
                     "next function after CalculateBoxMonChecksum; first call GetMonData")
        self.try_rule("CalculateMonStats", adjacent_mon_functions)
        self.call_after_match("GetMonGender", "ChangePokemonNickname", "GetMonData")
        self.call("GetBoxMonGender", "GetMonGender")
        self.next("GetGenderFromSpeciesAndPersonality", "GetBoxMonGender")
        self.next("EncryptBoxMon", "GetGenderFromSpeciesAndPersonality", 4)
        self.next("DecryptBoxMon", "EncryptBoxMon")
        self.literal("gSpeciesInfo", "GetBoxMonGender", "rom")
        def species_info_ptr():
            # Species 0 is empty; Bulbasaur, Ivysaur and Venusaur follow at 0x20-byte intervals.
            base_stats = (
                bytes.fromhex("2D31312D4141"),
                bytes.fromhex("3C3E3F3C5050"),
                bytes.fromhex("505253506464"),
            )
            bases = []
            start = 0
            while (bulbasaur := r.data.find(base_stats[0], start)) >= 0:
                start = bulbasaur + 1
                base = bulbasaur - 0x20
                if (base >= 0 and r.data[base:bulbasaur] == b"\x00" * 0x20
                        and all(r.data[bulbasaur + index * 0x20:
                                       bulbasaur + index * 0x20 + len(stats)] == stats
                                for index, stats in enumerate(base_stats))):
                    bases.append(base)
            if len(bases) != 1:
                raise NotFound(f"妙蛙种子起始的 0x20 字节种族表有 {len(bases)} 个候选")
            base = bases[0]
            for source in ("GetBoxMonGender", "GetGenderFromSpeciesAndPersonality"):
                if source not in self.values:
                    continue
                slots = {
                    literal for _, kind, value, literal in r.instructions(self.need(source))
                    if kind == "ldr" and literal >= 0 and value == ROM_BASE + base
                }
                if len(slots) == 1:
                    self.put("gSpeciesInfoPtr", slots.pop(),
                             f"{source} 的种族表指针；妙蛙种子位于 {base + 0x20:#x}")
                    return
                if len(slots) > 1:
                    raise NotFound(f"{source} 中有 {len(slots)} 个种族表指针字面量")
            raise NotFound(f"已找到种族表 {base:#x}，但未在性别函数中找到其指针字面量")
        if "gSpeciesInfoPtr" not in self.values:
            self.try_rule("gSpeciesInfoPtr", species_info_ptr)

        self.call("AddHatchedMonToParty", "ScriptHatchMon")
        self.call("GetSpeciesName", "AddHatchedMonToParty", 4)
        self.call("SpeciesToNationalPokedexNum", "AddHatchedMonToParty", 6)
        self.call("GetCurrentRegionMapSectionId", "AddHatchedMonToParty", 12)
        self.call("GetMapHeaderByGroupAndId", "GetCurrentRegionMapSectionId")
        self.literal("gSpeciesNames", "GetSpeciesName", "rom")
        self.call("SetLastHealLocationWarp", "ResetHealLocationFromDewford")
        def check_heal_location(candidate: int) -> None:
            r.literal(candidate, "rom")
            if any(instruction == "bl" for _, instruction, _, _ in r.instructions(candidate)):
                raise NotFound("恢复地点候选函数含有子函数调用")

        def heal_location_from_special():
            candidate = r.call(self.need("SetLastHealLocationWarp")).value
            check_heal_location(candidate)
            self.put("GetHealLocation", candidate,
                     "call in SetLastHealLocationWarp; ROM table and no calls")
        self.try_rule("GetHealLocation", heal_location_from_special)
        self.next("BagGetItemIdByPocketPosition", "SwapRegisteredBike")
        self.literal("gBagPockets", "BagGetItemIdByPocketPosition", "ram")

        self.ptr("gSpecialsPtr", "gSpecials")
        self.head("ScrCmd_special", "gSpecialsPtr")
        self.ptr("ScrCmd_specialPtr", "ScrCmd_special", thumb=True)
        self.copy("gScriptCmdTable", "ScrCmd_specialPtr", -0x25 * 4)
        if "gScriptCmdTable" not in self.values:
            def script_command_table():
                specials = self.need("gSpecials")
                candidates = set()
                references = r.refs(specials)
                functions = {r.function_before(reference) for reference in references}
                for reference in references:
                    try:
                        function = r.function_before(reference)
                        if not any(
                            instruction == "ldr" and value == ROM_BASE + specials
                            for _, instruction, value, _ in r.instructions(function)
                        ):
                            continue
                        for slot in r.refs(function + 1):
                            table = slot - 0x25 * 4
                            if table < 0 or not r.valid(table, 0x7C * 4):
                                continue
                            if (r.pointer_at(table + 0x25 * 4, thumb=True) != function
                                    or r.pointer_at(table + 0x26 * 4, thumb=True) not in functions
                                    or r.pointer_at(table + 0x26 * 4, thumb=True) == function):
                                continue
                            if all(r.pointer_at(table + index * 4, thumb=True) > 0
                                   for index in (0x25, 0x2C, 0x39, 0x45, 0x48, 0x7A, 0x7B)):
                                candidates.add((table, function, reference, slot))
                    except NotFound:
                        continue
                if len(candidates) != 1:
                    raise NotFound(f"脚本命令表结构校验得到 {len(candidates)} 个候选")
                table, function, reference, slot = candidates.pop()
                # Hacks may prepend commands. This base preserves vanilla opcode
                # indices for the lookups below; it need not be the physical start.
                self.put("gScriptCmdTable", table,
                         f"vanilla-index base via {function:#x}, {reference:#x}, {slot:#x}")
            self.try_rule("gScriptCmdTable", script_command_table)
        for name, index in (
            ("ScrCmd_giveegg", 0x7A), ("ScrCmd_warp", 0x39),
            ("ScrCmd_initclock", 0x2C), ("ScrCmd_removeitem", 0x45),
            ("ScrCmd_checkitemtype", 0x48), ("ScrCmd_setmonmove", 0x7B),
        ):
            self.table(name, "gScriptCmdTable", index)
        self.call("ScriptGiveEgg", "ScrCmd_giveegg", 3)
        self.call("CreateEgg", "ScriptGiveEgg")
        self.call("SetMonData", "ScriptGiveEgg", 2)
        self.call("GiveMonToPlayer", "ScriptGiveEgg", 3)
        self.call("CreateMon", "CreateEgg")
        if "CalculateMonStats" not in self.values:
            def mon_functions_from_create_mon():
                create_mon = self.need("CreateMon")
                if (r.call(create_mon).value != self.need("ZeroMonData")
                        or r.call(create_mon, 3).value != self.need("SetMonData")
                        or r.call(create_mon, 4).value != self.need("SetMonData")):
                    raise NotFound("CreateMon 的清零和写入调用序列不匹配")
                stats = r.call(create_mon, 5).value
                if r.call(stats).value != self.need("GetMonData"):
                    raise NotFound("CreateMon 的能力计算候选函数未调用 GetMonData")
                create_box_mon = r.call(create_mon, 2).value
                set_box_mon_data = r.call(create_box_mon, 8).value
                if (r.call(create_box_mon, 9).value != set_box_mon_data
                        or r.call(create_box_mon, 11).value != set_box_mon_data):
                    raise NotFound("CreateBoxMon 的数据写入调用序列不匹配")
                checksum = r.call(create_box_mon, 10).value
                self.put("CalculateBoxMonChecksum", checksum,
                         "CreateBoxMon checksum call between SetBoxMonData calls")
                self.put("CalculateMonStats", stats,
                         "CreateMon final call after SetMonData(level, mail)")
            self.try_rule("CalculateMonStats", mon_functions_from_create_mon)
        self.call("SetWarpDestination", "ScrCmd_warp", 5)
        if "GetHealLocation" not in self.values:
            def heal_location_from_warp():
                warp = self.need("SetWarpDestination")
                candidates = set()
                for function in range(warp + 2, min(warp + 0x400, len(r.data) - 1), 2):
                    if r.u16(function) & 0xFF00 != 0xB500:
                        continue
                    try:
                        first = r.call(function)
                        if r.call(function, 2).value != warp:
                            continue
                        check_heal_location(first.value)
                        candidates.add(first.value)
                    except NotFound:
                        continue
                if len(candidates) != 1:
                    raise NotFound(f"传送函数附近有 {len(candidates)} 个恢复地点候选")
                self.put("GetHealLocation", candidates.pop(),
                         "call before SetWarpDestination in nearby heal warp function")
            self.try_rule("GetHealLocation", heal_location_from_warp)
        self.call("DoWarp", "ScrCmd_warp", 6)
        self.call("ResetInitialPlayerAvatarState", "ScrCmd_warp", 7)
        self.call("RtcInitLocalTimeOffset", "ScrCmd_initclock", 5)
        self.call("RemoveBagItem", "ScrCmd_removeitem", 5)
        self.call("GetPocketByItemId", "ScrCmd_checkitemtype", 3)
        self.call("GetItemPocket", "GetPocketByItemId")
        self.literal("gItems", "GetItemPocket", "rom")
        self.next("ClearItemSlots", "GetPocketByItemId")
        self.call("SetBagItemQuantity", "ClearItemSlots")
        self.literal("gSaveBlock2Ptr", "SetBagItemQuantity", "ram")
        self.call("ScriptSetMonMoveSlot", "ScrCmd_setmonmove", 2)
        self.call("SetMonMoveSlot", "ScriptSetMonMoveSlot")
        self.literal("gBattleMoves", "SetMonMoveSlot", "rom")

        def wild_mon():
            pattern = "30B50006050E124C201C0621????????0028"
            self.put("CanEncounterWildMon", r.pattern(pattern), f"pattern {pattern}")
        self.try_rule("CanEncounterWildMon", wild_mon)
        if "CanEncounterWildMon" not in self.values:
            def ability_fallback():
                anchor = r.pattern("02010002000101020001000200020100010200")
                pointer = r.unique_ref(anchor)
                get_mon_data = self.need("GetMonData")
                cursor = pointer
                for _ in range(10):
                    function = r.next_function(cursor)
                    cursor = function + 2
                    try:
                        first_call = r.call(function)
                        if first_call.value != get_mon_data:
                            continue
                        observed = ThumbEmulator(r).run_until_call(function, 1000)
                        if observed.site != first_call.site or observed.registers[1] != 6:
                            continue
                        ability_call = r.call(observed.site + 4)
                        self.put("CanEncounterWildMon", function,
                                 "Pike heal count reference and emulated GetMonData(r1=6)")
                        self.put("GetMonAbility", ability_call.value,
                                 "call after emulated GetMonData(r1=6)", ability_call.site)
                        return
                    except NotFound:
                        continue
                raise NotFound("候选函数中未观察到 GetMonData(r1=6) 后的特性调用")
            self.try_rule("GetMonAbility", ability_fallback)
        if "GetMonAbility" not in self.values:
            self.call("GetMonAbility", "CanEncounterWildMon", 2)
        self.call("GetAbilityBySpecies", "GetMonAbility", 3)

        def itemfinder():
            for pattern in (
                "10B5041C2406240E2720????????044904480860201C",
                "80B581B000AF02003B001A702720????????074B074A1A603B001B781800",
            ):
                try:
                    self.put("ItemUseOutOfBattle_Itemfinder", r.pattern(pattern), f"pattern {pattern}")
                    return
                except NotFound:
                    pass
            raise NotFound("两个探宝器特征均未找到或存在多个匹配")
        self.try_rule("ItemUseOutOfBattle_Itemfinder", itemfinder)
        self.literal("sItemUseOnFieldCB", "ItemUseOutOfBattle_Itemfinder", "ram")
        self.call("SetUpItemUseOnFieldCallback", "sItemUseOnFieldCB", after=True)

        self.signature("EventScript_UseDive", "697C2301210D8006000601??????pp7F000D809D000D809D0101000F00??????pp0905210D8000000601")
        self.ptr("EventScript_UseDivePtr", "EventScript_UseDive")
        self.head("TrySetupDiveDownScript", "EventScript_UseDivePtr")

        def final_call():
            start = self.need("TrySetupDiveDownScript")
            calls = [ref for ref in r.instructions(start) if ref[1] == "bl" and r.valid(ref[2], 2)]
            if not calls:
                raise NotFound("TrySetupDiveDownScript 中没有有效的函数调用")
            site, _, target, _ = calls[-1]
            self.put("ScriptContext_SetupScript", target, "last call in TrySetupDiveDownScript", site)
        self.try_rule("ScriptContext_SetupScript", final_call)
        if "ScriptContext_SetupScript" not in self.values:
            def script_setup_from_command_table():
                # Walk back from ScrCmd_special to the first entry in the physical
                # command table. In rebuilt ROMs its opcode index may have shifted.
                special_slot = self.need("gScriptCmdTable") + 0x25 * 4
                table = special_slot
                while table > max(0, special_slot - 0x1000):
                    try:
                        r.pointer_at(table - 4, thumb=True)
                    except NotFound:
                        break
                    table -= 4
                candidates = set()
                # A preceding unrelated Thumb pointer may abut the table.
                # The actual start is referenced by several context functions.
                for start in range(table, min(table + 0x20, special_slot) + 1, 4):
                    references = r.refs(start)
                    if len(references) < 2:
                        continue
                    try:
                        functions = {r.function_before(reference) for reference in references}
                        calls = {
                            function: [(site, target) for site, kind, target, _ in r.instructions(function)
                                       if kind == "bl" and r.valid(target, 2)]
                            for function in functions
                        }
                        for init, init_calls in calls.items():
                            if len(init_calls) != 1:
                                continue
                            context = r.literal(init, "ram").value
                            for setup, setup_calls in calls.items():
                                if (setup != init and len(setup_calls) == 3
                                        and setup_calls[0][1] == init_calls[0][1]
                                        and r.literal(setup, "ram").value == context):
                                    candidates.add((setup, start))
                    except NotFound:
                        continue
                if len(candidates) != 1:
                    raise NotFound(f"脚本上下文初始化和设置函数得到 {len(candidates)} 个候选")
                setup, table = candidates.pop()
                self.put("ScriptContext_SetupScript", setup,
                         f"shared InitScriptContext and context from table {table:#x}")
            self.try_rule("ScriptContext_SetupScript", script_setup_from_command_table)

    def report(self, symbols: dict) -> dict:
        results = {}
        for name in symbols:
            if name in self.conflicts:
                results[name] = {"status": "冲突", "reason": self.conflicts[name]}
            elif name in self.values:
                value = self.values[name]
                address = (value if name in VALUE_SYMBOLS or 0x02000000 <= value < 0x04000000
                           else ROM_BASE + value)
                results[name] = {
                    "status": "候选",
                    "address": f"0x{address:X}" if name in VALUE_SYMBOLS else f"0x{address:08X}",
                    "source": self.sources[name],
                }
            elif name in MANUAL:
                reference = symbols[name].get("address", "未知")
                try:
                    int(str(reference), 16 if str(reference).lower().startswith("0x") else 10)
                    status = f"需人工处理，参考值：{reference}"
                except (ValueError, TypeError):
                    status = "需人工处理"
                reason = self.failures.get(name, MANUAL[name]) if self.layout == "tre3" else MANUAL[name]
                results[name] = {"status": status, "reason": reason}
            else:
                reason = self.failures.get(name)
                if reason is None and name.endswith("Ptr"):
                    reason = self.failures.get(name[:-3])
                results[name] = {
                    "status": "未定位",
                    "reason": reason or "尚无可靠的静态查找规则",
                }
        counts = {status: sum(item["status"].split("，", 1)[0] == status for item in results.values())
                  for status in ("候选", "冲突", "需人工处理", "暂不支持", "未定位")}
        message = (
            f"共 {len(results)} 项：找到候选 {counts['候选']}，"
            f"地址冲突 {counts['冲突']}，需人工处理 {counts['需人工处理']}，"
            f"暂不支持 {counts['暂不支持']}，未定位 {counts['未定位']}。"
        )
        report = {"message": message, "summary": counts, "symbols": results}
        if self.layout == "tre3":
            # Keep importer-compatible statuses, but distinguish missing rules from failures.
            for name, result in results.items():
                if name in self.conflicts:
                    state = "conflict"
                elif name in self.values:
                    state = "candidate"
                elif name not in self.attempted:
                    state = "not_implemented"
                    result["reason"] = "火箭队版本 3.x 的专用查找规则尚未实现；未执行定位搜索"
                elif result.get("reason", "").startswith("依赖项"):
                    state = "dependency_missing"
                else:
                    state = "rule_failed"
                result["lookupState"] = state
            report["ruleCoverage"] = {
                state: sum(result["lookupState"] == state for result in results.values())
                for state in ("candidate", "conflict", "not_implemented",
                              "dependency_missing", "rule_failed")
            }
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path, help="input GBA ROM; read only")
    parser.add_argument("--version", help="report label; unknown compatible TRE ROMs need no existing profile")
    parser.add_argument("--schema-version", help="optional symbol template; does not reuse its addresses")
    parser.add_argument("--layout", choices=("auto", "legacy", "tre3"), default="auto",
                        help="auto checks ROM structures; hashes only label known samples")
    parser.add_argument("--config", type=Path, default=CONFIG, help="symbol schema to report against")
    parser.add_argument("--output", type=Path, help="override the default .json report path")
    args = parser.parse_args()

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError("config must be a JSON object")
        for name, entry in config.items():
            if not isinstance(entry, dict):
                raise ValueError(f"{name}: version config must be an object")
            defines = entry.get("defines", [])
            if not isinstance(defines, list) or not all(isinstance(define, str) for define in defines):
                raise ValueError(f"{name}.defines must be an array of strings")
        rom = Rom(args.rom.read_bytes())
        detected, digest = identify(rom.data)
        requested_version = args.version.upper() if args.version else None
        if requested_version and re.fullmatch(r"[A-Z0-9_]+", requested_version) is None:
            raise ValueError("version label must contain only letters, digits and underscores")
        requested_profile = config.get(requested_version, {})
        requested_schema = config.get(args.schema_version.upper(), {}) if args.schema_version else {}
        if not isinstance(requested_profile, dict) or not isinstance(requested_schema, dict):
            raise ValueError("requested version and schema must be config objects")
        # TRE_210 uses the legacy layout; only the actual profile macro selects 3.x.
        expect_tre = ("TRE_3X" in requested_profile.get("defines", [])
                      or "TRE_3X" in requested_schema.get("defines", []))
        layout = args.layout
        probe_error = None
        if layout != "legacy":
            try:
                validate_layout(rom)
            except NotFound as exc:
                probe_error = str(exc)
                if layout == "tre3" or expect_tre:
                    raise
            if layout == "auto":
                layout = "tre3" if probe_error is None else "legacy"

        # Hashes label inspected samples; structure alone selects the rules.
        version = requested_version or ((detected or "TRE_3X_UNKNOWN")
                                        if layout == "tre3" else "LEGACY_UNKNOWN")
        if args.schema_version:
            schema_version = args.schema_version.upper()
        elif version in config:
            schema_version = version
        else:
            templates = [name for name, entry in config.items()
                         if isinstance(entry, dict) and isinstance(entry.get("symbols"), dict)
                         and (("TRE_3X" in entry.get("defines", [])) == (layout == "tre3"))]
            if not templates:
                raise ValueError(f"config needs a symbol schema matching layout {layout}")
            schema_version = templates[0]
        profile = config.get(schema_version)
        if not isinstance(profile, dict):
            raise ValueError(f"unknown symbol schema: {schema_version}")
        symbols = profile.get("symbols")
        if (not isinstance(symbols, dict) or not symbols
                or not all(isinstance(metadata, dict) for metadata in symbols.values())):
            raise ValueError("symbols must be a non-empty object of symbol metadata")
        tre_profile = "TRE_3X" in profile.get("defines", [])
        if (layout == "tre3") != tre_profile:
            raise ValueError("selected symbol schema does not match the detected/selected layout")
        schema_template = version != schema_version
        if schema_template:
            # Borrow metadata only, for either layout; template addresses are not evidence.
            symbols = {name: {**metadata, "address": "需人工处理"}
                       for name, metadata in symbols.items()}
        suffix = f"_{digest[:8]}" if version in {"TRE_3X_UNKNOWN", "LEGACY_UNKNOWN"} else ""
        prefix = f"{version}{suffix}_"
        output = args.output or RESULT_DIR / f"{prefix}{args.rom.stem}_offsets.json"
        if output.suffix.lower() != ".json":
            raise ValueError("output must use a .json filename")
        if output.resolve() in {args.rom.resolve(), args.config.resolve(), CONFIG.resolve()}:
            raise ValueError("output must differ from the input ROM and project/selected configs")
        finder = Finder(rom, layout)
        finder.find()
        report = {
            "rom": str(args.rom),
            "version": version,
            "schemaVersion": schema_version,
            "schemaUsedAsTemplate": schema_template,
            "layout": layout,
            "sha256": digest,
            "detectedVersion": detected,
            "layoutEvidence": finder.evidence,
            "layoutProbeFailure": probe_error,
            "note": "Candidates require review against the target ROM; this is not a build config.",
            **finder.report(symbols),
        }
        result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(result, encoding="utf-8")
        print(f"Wrote {output}")
        return 0
    except (OSError, KeyError, ValueError, NotFound) as exc:
        parser.exit(2, f"finder: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
