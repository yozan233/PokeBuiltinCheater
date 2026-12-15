"""Independent, read-only rules for the inspected Dragonsden TRE 3.x layout."""

from __future__ import annotations

import hashlib

from thumb import NotFound, Rom
from tre3_functions import find_mon_access, find_decompress, menu_index_references

KNOWN_ROMS = {
    "1047ccbd1eef7a6c85c8b15a5357616b1fd791ecaf319f67d77f84e766972f19": "TRE_301",
    "34f3e114e6210a17ccbc59accc4c0702e2a0a2222d52d02d3c0d86f274c5faf0": "TRE_304",
    "881d8636e0920dd021cbfeed1243e7cf6179b0aad1e24e16391ad172693d3875": "TRE_305",
}
SPECIES_SIZE = 0xA8
ITEM_SIZE = 0x2C
MOVE_SIZE = 0x3C
SLOTS = {"species": 0x1BC, "items": 0x1C8, "moves": 0x1CC, "icon_palettes": 0x140}
ACCENTS = {0x02: "A", 0x06: "E", 0x0E: "O", 0x12: "U", 0x14: "N",
           0x17: "a", 0x1B: "e", 0x23: "o", 0x27: "u", 0x29: "n",
           0x5A: "I", 0x6F: "i"}


def identify(data: bytes) -> tuple[str | None, str]:
    """Return known-sample metadata only; never select or gate lookup rules."""
    digest = hashlib.sha256(data).hexdigest()
    return KNOWN_ROMS.get(digest), digest


def text_bytes(r: Rom, offset: int, capacity: int) -> bytes:
    if not r.valid(offset, capacity):
        raise NotFound(f"名称范围无效：{offset:#x}，容量 {capacity}")
    end = r.data.find(b"\xFF", offset, offset + capacity)
    if end < 0:
        raise NotFound(f"名称缺少终止符：{offset:#x}")
    return r.data[offset:end]


def normalize(text: bytes) -> str:
    chars = []
    for value in text:
        if 0xBB <= value <= 0xD4:
            chars.append(chr(ord("A") + value - 0xBB))
        elif 0xD5 <= value <= 0xEE:
            chars.append(chr(ord("a") + value - 0xD5))
        elif 0xA1 <= value <= 0xAA:
            chars.append(chr(ord("0") + value - 0xA1))
        else:
            chars.append(ACCENTS.get(value, " " if value == 0 else "?"))
    return "".join(chars).casefold()


def encode(text: str) -> bytes:
    chars = []
    for value in text:
        if "A" <= value <= "Z":
            chars.append(0xBB + ord(value) - ord("A"))
        elif "a" <= value <= "z":
            chars.append(0xD5 + ord(value) - ord("a"))
        elif value == "ñ":
            chars.append(0x29)
        elif value == "Ñ":
            chars.append(0x14)
        elif value == " ":
            chars.append(0)
        else:
            raise ValueError(f"不支持的查找名称字符：{value}")
    return bytes(chars) + b"\xFF"


def matches(r: Rom, needle: bytes):
    start = 0
    while (offset := r.data.find(needle, start)) >= 0:
        yield offset
        start = offset + 1


def validate_layout(r: Rom) -> dict[str, int]:
    if len(r.data) != 0x2000000 or r.data[0xAC:0xB0] != b"BPEE":
        raise NotFound("火箭队版本 3.x 的查找规则要求 32 MiB 的 BPEE ROM")
    if r.data[0x108:0x11F] != b"pokemon emerald version":
        raise NotFound("GFRomHeader 的 Emerald 游戏名称不匹配")
    tables = {name: r.pointer_at(slot) for name, slot in SLOTS.items()}
    if any(table % 4 for table in tables.values()):
        raise NotFound("GFRomHeader 表指针不是四字节对齐地址")
    for species, name in enumerate(("bulbasaur", "ivysaur", "venusaur"), 1):
        record = tables["species"] + species * SPECIES_SIZE
        if not r.valid(record, SPECIES_SIZE) or not all(r.data[record:record + 6]):
            raise NotFound(f"种族 {species} 的 0xA8 记录/六项种族值无效")
        if normalize(text_bytes(r, record + 0x2C, 13)) != name:
            raise NotFound(f"种族 {species} 的内联名称 +0x2C 不匹配")
        for field in (0x58, 0x60, 0x64):
            if not r.valid(r.pointer_at(record + field), 32):
                raise NotFound(f"种族 {species} 的图像或调色板指针无效")
        abilities = [r.u16(record + 0x18 + slot * 2) for slot in range(3)]
        if not any(abilities) or not all(value < 0x1000 for value in abilities):
            raise NotFound(f"种族 {species} 的三个 u16 特性字段无效")
    for item in range(1, 6):
        record = tables["items"] + item * ITEM_SIZE
        if not r.valid(record, ITEM_SIZE) or r.u16(record + 4) != item:
            raise NotFound(f"道具 {item} 的 0x2C 新布局/精灵球编号不匹配")
        if not text_bytes(r, r.pointer_at(record + 0x14), 20):
            raise NotFound(f"道具 {item} 的名称指针 +0x14 无效")
        for field, size in ((0x0C, 1), (0x24, 1), (0x28, 32)):
            if not r.valid(r.pointer_at(record + field), size):
                raise NotFound(f"道具 {item} 的说明/图像/调色板指针无效")
    for move in (1, 2, 7):
        record = tables["moves"] + move * MOVE_SIZE
        if not r.valid(record, MOVE_SIZE):
            raise NotFound(f"招式 {move} 的 0x3C 记录越界")
        if not text_bytes(r, r.pointer_at(record), 29):
            raise NotFound(f"招式 {move} 的名称指针无效")
        r.pointer_at(record + 4)
        packed = r.u16(record + 0x0A)
        if ((packed >> 5) & 3) == 3 or (r.data[record + 0x0C] & 127) > 100:
            raise NotFound(f"招式 {move} 的分类/命中率位域无效")
        if not r.data[record + 0x0E]:
            raise NotFound(f"招式 {move} 的 PP 字段无效")
    for index in range(3):
        palette = r.pointer_at(tables["icon_palettes"] + index * 8)
        if not r.valid(palette, 32):
            raise NotFound("图标调色板表的原始调色板指针无效")
    return tables


def item_records(r: Rom, table: int) -> list[dict]:
    records = []
    # Both zero-filled slots and valid records with empty names are legal.
    # A terminated empty name is not by itself evidence of the table end.
    for item in range(0x1000):
        record = table + item * ITEM_SIZE
        if not r.valid(record, ITEM_SIZE):
            raise NotFound("道具表扫描越过 ROM，不能确认表尾")
        if r.data[record:record + ITEM_SIZE] == bytes(ITEM_SIZE):
            records.append({"id": item, "empty": True})
            continue
        try:
            name = normalize(text_bytes(r, r.pointer_at(record + 0x14), 20))
            pocket = r.data[record + 0x1E] >> 3
            use_type = r.data[record + 0x20]
            callback_pointer = r.u32(record + 8)
            if not name:
                # Unnamed reserved items still have valid descriptions and graphics.
                for field, size in ((0x0C, 1), (0x24, 1), (0x28, 32)):
                    if not r.valid(r.pointer_at(record + field), size):
                        raise NotFound("空名称道具的说明/图像/调色板指针无效")
            if callback_pointer:
                callback = r.pointer_at(record + 8, thumb=True)
                if not r.valid(callback, 2):
                    raise NotFound("道具回调超出 ROM")
            else:
                callback = None
        except NotFound:
            if item < 6:
                raise
            return records
        records.append({"id": item, "empty": False, "name": name, "pocket": pocket,
                        "type": use_type, "importance": r.data[record + 0x1E] & 3,
                        "callback": callback, "record": record})
    raise NotFound("道具扫描达到上限，不能确认表尾")


def find_tre3(finder) -> None:
    r = finder.rom
    tables = validate_layout(r)
    finder.evidence = {"header": "0x08000100", "speciesSize": SPECIES_SIZE,
                       "itemSize": ITEM_SIZE, "moveSize": MOVE_SIZE,
                       "tables": {name: f"0x{0x08000000 + value:08X}"
                                  for name, value in tables.items()}}
    for symbol, name in (("gSpeciesInfoPtr", "species"), ("gItemsPtr", "items"),
                         ("gBattleMovesPtr", "moves"), ("gMonIconPaletteTablePtr", "icon_palettes")):
        finder.put(symbol, SLOTS[name], f"validated TRE 3.x GFRomHeader.{name} pointer slot")
    finder.put("TRE_3X_LAYOUT", 1, "validated 0xA8 / 0x2C / 0x3C TRE 3.x layouts")

    def items():
        records = item_records(r, tables["items"])
        finder.put("ITEM_TABLE_COUNT", len(records),
                   "candidate end after valid pointer-name records, including reserved zero slots")
        finder.evidence["emptyItemSlots"] = [item["id"] for item in records if item["empty"]]
        finder.evidence["unnamedItemSlots"] = [item["id"] for item in records
                                               if not item["empty"] and not item["name"]]
        return records

    records = []
    def scan_items():
        nonlocal records
        records = items()
    finder.try_rule("ITEM_TABLE_COUNT", scan_items)

    def repel():
        chosen = [item for item in records if not item["empty"]
                  and "repel" in item["name"] and item["callback"] is not None]
        callbacks = {item["callback"] for item in chosen}
        if len(chosen) < 2 or len(callbacks) != 1:
            raise NotFound(f"至少两个驱虫道具的共享回调得到 {len(callbacks)} 个候选")
        callback = next(iter(callbacks))
        if r.u16(callback) & 0xFF00 != 0xB500:
            raise NotFound("驱虫道具共享回调没有 Thumb push {..., lr} 入口")
        finder.put("ItemUseOutOfBattle_Repel", callback,
                   f"shared field callback +0x08 of repel items {[item['id'] for item in chosen]}")
    finder.try_rule("ItemUseOutOfBattle_Repel", repel)

    keys = [item for item in records if not item["empty"] and item["importance"]
            and item["callback"] is not None
            and item["name"] in {"bici acro", "bici carrera", "monedero", "kit explorador"}]
    def key_pocket():
        pockets = {item["pocket"] for item in keys}
        if len(keys) < 2 or len(pockets) != 1 or 0 in pockets:
            raise NotFound("至少两个已命名重要道具的口袋字段 +0x1E 未得到唯一编号")
        finder.put("POCKET_KEY_ITEMS", next(iter(pockets)), "shared high 5 bits at named key items +0x1E")
    finder.try_rule("POCKET_KEY_ITEMS", key_pocket)

    def field_type():
        finder.evidence["keyItemUseTypes"] = [
            {"id": item["id"], "name": item["name"], "type": item["type"]} for item in keys
        ]
        types = {item["type"] for item in keys}
        if len(keys) < 2 or len(types) != 1 or 0 in types:
            raise NotFound("至少两个已命名重要道具 +0x20 未共同确认非零场外使用类型")
        value = next(iter(types))
        finder.put("ITEM_USE_FIELD", value,
                   f"shared +0x20 field-use type of key items {[item['id'] for item in keys]}")
    finder.try_rule("ITEM_USE_FIELD", field_type)

    menu_symbols = ("gText_MenuExitPtr", "StartMenuExitCallbackPtr", "StartMenuExitCallback")
    finder.attempted.update(menu_symbols)
    finder.try_rule("StartMenuExitCallbackPtr", lambda: find_menu(finder))
    if "StartMenuExitCallbackPtr" not in finder.values:
        reason = finder.failures["StartMenuExitCallbackPtr"]
        for name in menu_symbols:
            finder.failures.setdefault(name, reason)
    finder.try_rule("gNatureInfo", lambda: find_natures(finder))
    finder.try_rule("GetMonData", lambda: find_mon_access(finder))
    if "GetMonData" not in finder.values:
        finder.attempted.add("SetMonData")
        incompatible_setters = finder.evidence.get("monSetterAbiIncompatible", [])
        if incompatible_setters:
            addresses = ", ".join(item["address"] for item in incompatible_setters)
            finder.failures["SetMonData"] = f"发现字段 ABI 不兼容的配对 setter {addresses}；仅保留布局证据，完整 Box 字段映射及写回语义仍待确认"
        else:
            finder.failures["SetMonData"] = "依赖项 GetMonData 未定位：" + finder.failures["GetMonData"]
    finder.try_rule("DecompressDataWithHeaderWram", lambda: find_decompress(finder))

    for name in ("GetMonData", "SetMonData", "MON_DATA_SIZE", "gPlayerParty", "gPlayerPartyCount",
                 "DecompressDataWithHeaderWram", "gSaveBlock1Ptr", "gSaveBlock2Ptr"):
        finder.failures.setdefault(name, "火箭队版本 3.x 的表头不提供此函数/变量；尚无独立的已验证定位规则")


def menu_record(r: Rom, slot: int) -> tuple[str, int]:
    if slot % 4 or not r.valid(slot, 8):
        raise NotFound("菜单记录范围或对齐无效")
    name = normalize(text_bytes(r, r.pointer_at(slot), 64)).strip()
    callback = r.pointer_at(slot + 4, thumb=True)
    if not name or not r.valid(callback, 2):
        raise NotFound("菜单名称或回调无效")
    return name, callback


def find_menu(finder) -> None:
    r = finder.rom
    candidates = {}
    bag_names = {"mochila", "bolsa", "bag"}
    save_names = {"guardar", "save"}
    option_names = {"opciones", "opcion", "options", "option"}
    exit_names = {"salir", "cerrar", "exit"}
    for label in ("Salir", "SALIR", "Cerrar", "CERRAR", "Exit", "EXIT"):
        for text in matches(r, encode(label)):
            for exit_slot in r.refs(text):
                if exit_slot % 4:
                    continue
                try:
                    exit_name, exit_callback = menu_record(r, exit_slot)
                    if exit_name not in exit_names:
                        continue
                    # Determine a bounded contiguous menu around the exit entry.
                    # Exit need not have index 7, and extended menus can have >8 entries.
                    records = {exit_slot: (exit_name, exit_callback)}
                    for direction in (-1, 1):
                        for distance in range(1, 33):
                            slot = exit_slot + direction * distance * 8
                            try:
                                records[slot] = menu_record(r, slot)
                            except NotFound:
                                break
                        else:
                            raise NotFound("连续菜单记录超过边界，不能确认表范围")
                    table = min(records)
                    names = [name for name, _ in records.values()]
                    callbacks = {callback for _, callback in records.values()}
                    if (len(records) < 6 or len(callbacks) < 6
                            or not bag_names.intersection(names)
                            or not save_names.intersection(names)
                            or not option_names.intersection(names)
                            or not any("pokemon" in name for name in names)
                            or not any("pokedex" in name for name in names)):
                        continue
                    references = menu_index_references(r, table, (exit_slot - table) // 8)
                    if not references:
                        continue
                    # Multiple matches in one table are ambiguous too.
                    candidates[(table, exit_slot)] = (exit_callback, len(records), references)
                except NotFound:
                    continue
    finder.evidence["startMenuCandidates"] = [
        {"table": f"0x{0x08000000 + table:08X}", "exitSlot": f"0x{0x08000000 + slot:08X}",
         "entries": info[1], "indexedCallbackReads": info[2]}
        for (table, slot), info in candidates.items()
    ]
    if len(candidates) != 1:
        raise NotFound(f"菜单语义/连续记录/回调/引用验证得到 {len(candidates)} 个候选")
    (table, slot), (callback, count, _) = next(iter(candidates.items()))
    finder.put("gText_MenuExitPtr", slot, f"validated {count}-entry menu {table:#x}; exit by name")
    finder.put("StartMenuExitCallbackPtr", slot + 4, f"callback slot paired with exit at {slot:#x}")
    finder.put("StartMenuExitCallback", callback, f"exit callback in validated menu {table:#x}")


def nature_table(r: Rom, table: int, stride: int) -> list[str]:
    if table % 4 or not r.valid(table, 25 * stride):
        raise NotFound("性格表范围或对齐无效")
    names = [normalize(text_bytes(r, r.pointer_at(table + i * stride), 25)).strip()
             for i in range(25)]
    if names[:2] not in (["fuerte", "hurana"], ["hardy", "lonely"]):
        raise NotFound("性格表前两项名称不匹配")
    if any(not name or "?" in name for name in names) or len(set(names)) != 25:
        raise NotFound("25 个性格名称缺失、编码不支持或重复")
    return names


def find_natures(finder) -> None:
    r = finder.rom
    arrays = {}
    structures = {}
    for label in ("Fuerte", "FUERTE", "Hardy", "HARDY"):
        for first in matches(r, encode(label)):
            for table in r.refs(first):
                if table % 4:
                    continue
                for stride in (4, 12, 16, 20, 24, 28, 32):
                    try:
                        names = nature_table(r, table, stride)
                        references = [slot for slot in r.refs(table) if slot % 4 == 0]
                        if not references:
                            continue
                        if stride == 4:
                            arrays[table] = (min(references), names)
                        else:
                            # NatureInfo contains statUp/statDown, not just a name pointer.
                            widths = []
                            for width in (1, 4):
                                if all(
                                    int.from_bytes(r.data[table + i * stride + 4:
                                                         table + i * stride + 4 + width], "little") == i // 5 + 1
                                    and int.from_bytes(r.data[table + i * stride + 4 + width:
                                                             table + i * stride + 4 + width * 2], "little") == i % 5 + 1
                                    for i in range(25)
                                ):
                                    widths.append(width)
                            if len(widths) == 1:
                                structures[(table, stride)] = {
                                    "table": f"0x{0x08000000 + table:08X}", "stride": stride,
                                    "statWidth": widths[0], "compatiblePointerArray": False,
                                }
                    except NotFound:
                        continue
    finder.evidence["natureInfoTables"] = list(structures.values())
    finder.evidence["naturePointerArrays"] = [f"0x{0x08000000 + table:08X}" for table in arrays]
    supported = [(table, info) for (table, stride), info in structures.items()
                 if stride == 20 and info["statWidth"] == 1]
    if len(supported) != 1:
        raise NotFound(f"20 字节/单字节统计字段的 NatureInfo 表得到 {len(supported)} 个候选")
    table, _ = supported[0]
    finder.put("gNatureInfo", table,
               "direct 20-byte NatureInfo table; 25 distinct names and statUp/statDown matrix")
