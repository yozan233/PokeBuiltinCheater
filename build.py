#!/usr/bin/env python3
"""构建含有内置修改器的 GBA 副本"""

from __future__ import annotations

import argparse
import configparser
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "rom_offsets.json"

INSERT_ADDRESS = 0x08F20000  # 首次链接估算尺寸使用，最终写入地址自动选择空闲区。

ENGLISH_RESOURCE = True  # True 定义 ENGLISH_RESOURCE 宏并使用英文资源；False 使用中文。

# 模式配置。道具编号以目标 ROM 的道具表为准。
ITEM_ID = None  # None 使用目标版本的 NEW_GAME_ITEM；也可填写道具编号。
ITEM_AS_KEY_ITEM = False
ITEM_ENTRY_SIZE = 0x2C

ROM_BASE = 0x08000000
ROM_MAX_SIZE = 32 * 1024 * 1024

TOOLS_DIR = ROOT / "tools"
BUILD_DIR = ROOT / "build"
LINKER_OUTPUT_PATH = BUILD_DIR / "rom_offsets.ld"
ASM_OUTPUT_PATH = BUILD_DIR / "insert.asm"
LINKED_OUTPUT_PATH = BUILD_DIR / "linked.o"

BUILD_TARGETS = (
    "CHUAN_SHUO_1585", "TRE_210", "CHUAN_SHUO_1668",
    "TRE_301", "TRE_304", "TRE_305", "TRE_306",
    "TRE_307", "TRE_308", "TRE_309", "TRE_310", "TRE_310_REV1",
)

SOURCES_PATH = ROOT / "build_sources.ini"
C_FLAGS = (
    "-std=gnu11", "-mthumb", "-mthumb-interwork", "-mcpu=arm7tdmi",
    "-fno-inline", "-mlong-calls", "-march=armv4t", "-Wall", "-Wextra",
    "-Wconversion", "-O2", "-w",
)

VERSION_RE = re.compile(r"^[A-Z0-9_]+$")
SYMBOL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ADDRESS_RE = re.compile(r"^0[xX][0-9A-Fa-f]{1,8}$")



class BuildError(RuntimeError):
    pass


def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise BuildError(f"duplicate key in rom_offsets.json: {key}")
        result[key] = value
    return result


def parse_address(value: str, label: str) -> int:
    if not isinstance(value, str) or ADDRESS_RE.fullmatch(value) is None:
        raise BuildError(f"{label} must be a hexadecimal string such as 0x08000000")
    return int(value, 16)


def load_version(version: str) -> dict[str, Any]:
    if VERSION_RE.fullmatch(version) is None:
        raise BuildError(f"invalid version name: {version}")

    with CONFIG_PATH.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file, object_pairs_hook=reject_duplicate_keys)

    if not isinstance(config, dict):
        raise BuildError("rom_offsets.json must contain a top-level object")
    if "versions" in config:
        raise BuildError("rom_offsets.json must not contain a top-level 'versions' object")

    version_config = config.get(version)
    if not isinstance(version_config, dict):
        supported = ", ".join(config.keys())
        raise BuildError(f"unknown version {version}; supported versions: {supported}")

    project = version_config.get("project")
    defines = version_config.get("defines")
    symbols = version_config.get("symbols")
    if not isinstance(project, str) or not project:
        raise BuildError(f"{version}.project must be a non-empty string")
    if not isinstance(defines, list):
        raise BuildError(f"{version}.defines must be an array")
    for define in defines:
        if not isinstance(define, str) or SYMBOL_RE.fullmatch(define) is None:
            raise BuildError(f"invalid compiler define in {version}: {define!r}")
    if not isinstance(symbols, dict) or not symbols:
        raise BuildError(f"{version}.symbols must be a non-empty object")

    for name, symbol in symbols.items():
        if not isinstance(name, str) or SYMBOL_RE.fullmatch(name) is None:
            raise BuildError(f"invalid linker symbol name in {version}: {name!r}")
        if not isinstance(symbol, dict):
            raise BuildError(f"{version}.{name} must be an object")
        parse_address(symbol.get("address"), f"{version}.{name}.address")
        if not isinstance(symbol.get("thumb", False), bool):
            raise BuildError(f"{version}.{name}.thumb must be a boolean")
        note = symbol.get("note")
        if note is not None:
            if not isinstance(note, str) or "\n" in note or "\r" in note or "*/" in note:
                raise BuildError(f"{version}.{name}.note is not a valid one-line comment")

    return version_config


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.tmp")
    with temp_path.open("w", encoding="utf-8", newline="\n") as output_file:
        output_file.write(content)
    temp_path.replace(path)


def require_input_rom(version: str, version_config: dict[str, Any]) -> Path:
    filename = version_config.get("input_rom", f"{version.lower()}.gba")
    if (not isinstance(filename, str) or Path(filename).name != filename
            or Path(filename).suffix.lower() != ".gba"):
        raise BuildError(f"{version}.input_rom must be a GBA filename without a directory")
    input_rom = ROOT / filename
    if not input_rom.is_file():
        raise BuildError(f"input ROM was not found: {input_rom}")
    if not 0 < input_rom.stat().st_size <= ROM_MAX_SIZE:
        raise BuildError(f"{input_rom.name} must be non-empty and at most 32 MiB")
    return input_rom


def prepare(version: str) -> None:
    version_config = load_version(version)
    lines = [f"/* 由 build.py {version} 自动生成，请勿手动修改。 */"]
    for name, symbol in version_config["symbols"].items():
        value = symbol["address"]
        if symbol.get("thumb", False):
            value += "|1"
        line = f"{name} = {value};"
        note = symbol.get("note")
        if note:
            line += f" /* {note} */"
        lines.append(line)

    atomic_write_text(LINKER_OUTPUT_PATH, "\n".join(lines) + "\n")


def asm_path(value: str) -> str:
    if '"' in value or "\n" in value or "\r" in value:
        raise BuildError(f"invalid armips path: {value!r}")
    return value.replace("\\", "/")


def symbol_value(config: dict[str, Any], name: str, default: int | None = None) -> int:
    symbol = config["symbols"].get(name)
    if symbol is None:
        if default is not None:
            return default
        raise BuildError(f"missing ROM symbol: {name}")
    return parse_address(symbol["address"], name)


def rom_bytes(input_rom: Path, address: int, size: int) -> bytes:
    offset = address - ROM_BASE
    if size < 0 or offset < 0 or offset + size > input_rom.stat().st_size:
        raise BuildError(f"address is outside the input ROM: 0x{address:08X}")
    with input_rom.open("rb") as rom_file:
        rom_file.seek(offset)
        return rom_file.read(size)


def read_menu_hook(
    input_rom: Path, config: dict[str, Any]
) -> tuple[int, list[int]]:
    text_pointer = symbol_value(config, "gText_MenuExitPtr")
    callback_pointer = symbol_value(config, "StartMenuExitCallbackPtr")
    if not callback_pointer:
        raise BuildError("this rebuild target has no menu mapping; use --item or fill its menu addresses")
    # Older rebuild mappings use file offsets; TRE mappings use GBA addresses.
    if callback_pointer < ROM_BASE:
        callback_pointer += ROM_BASE
    if text_pointer and text_pointer < ROM_BASE:
        text_pointer += ROM_BASE
    callback = symbol_value(config, "StartMenuExitCallback") | 1
    if callback_pointer % 4:
        raise BuildError(f"rebuild menu callback pointer is unaligned: 0x{callback_pointer:08X}")
    actual_callback = int.from_bytes(rom_bytes(input_rom, callback_pointer, 4), "little")
    if actual_callback != callback:
        raise BuildError(
            f"rebuild menu callback does not match {input_rom.name} at 0x{callback_pointer:08X}: "
            f"expected 0x{callback:08X}, found 0x{actual_callback:08X}"
        )
    if text_pointer:
        if text_pointer % 4:
            raise BuildError("rebuild menu text pointer is unaligned")
        rom_bytes(input_rom, text_pointer, 4)
    # Match the source injector: update menu actions and fade comparisons in
    # the original image. The native callback imported in exit_asm is retained.
    data = input_rom.read_bytes()
    needle = callback.to_bytes(4, "little")
    references = []
    offset = data.find(needle)
    while offset >= 0:
        if offset % 4 == 0:
            references.append(ROM_BASE + offset)
        offset = data.find(needle, offset + 1)
    return text_pointer, references


def thumb_bl_target(address: int, instructions: bytes) -> int:
    first = int.from_bytes(instructions[:2], "little")
    second = int.from_bytes(instructions[2:4], "little")
    if first & 0xF800 != 0xF000 or second & 0xF800 != 0xF800:
        raise BuildError(f"expected a Thumb BL at 0x{address:08X}")
    displacement = ((first & 0x7FF) << 12) | ((second & 0x7FF) << 1)
    if displacement & 0x400000:
        displacement -= 0x800000
    return address + 4 + displacement


def read_through_wall_hook(input_rom: Path, config: dict[str, Any]) -> int:
    entry = symbol_value(config, "PlayerNotOnBikeMoving") & ~1
    collision = symbol_value(config, "CheckForPlayerAvatarCollision") & ~1
    tre = "TRE_3X" in config["defines"]
    hook = entry + symbol_value(config, "THROUGH_WALL_HOOK_OFFSET", 0x10 if tre else 0x0B)
    if tre:
        instructions = rom_bytes(input_rom, hook, 8)
        branch = int.from_bytes(instructions[6:8], "little")
        delta = (branch & 0xFF) * 2
        if delta & 0x100:
            delta -= 0x200
        matches = (
            hook == entry + 0x10 and hook % 4 == 0
            and thumb_bl_target(hook, instructions) == collision
            and instructions[4:6] == b"\x00\x28"
            and branch & 0xFF00 == 0xD100
            and hook + 10 + delta == entry + 0x76
        )
    else:
        # Odd-byte legacy hooks preserve the original argument move before
        # LDR/BX r1; their literal pointer is still word aligned.
        rocket = config["symbols"].get("THROUGH_WALL_HOOK_OFFSET") is None
        site = hook + 1 if rocket else hook - 1
        instructions = rom_bytes(input_rom, site - 2, 16)
        matches = (
            hook % 4 == 3 and instructions[2:4] == b"\x00\xF0"
            and thumb_bl_target(site, instructions[2:6]) == collision
        )
        if rocket:
            matches = matches and instructions[:2] == b"\x28\x1C" and instructions[6:12] == b"\x00\x06\x04\x0E\x00\x2C"
        else:
            matches = matches and instructions[:2] == b"\x18\x00" and instructions[6:14] == b"\x03\x00\x23\x70\x7B\x19\x1B\x78"
    if not matches:
        raise BuildError(f"rebuild through-wall hook does not match the input ROM at 0x{hook:08X}")
    return hook


def read_item_hook(input_rom: Path, version_config: dict[str, Any]) -> int:
    item_id = symbol_value(version_config, "NEW_GAME_ITEM") if ITEM_ID is None else ITEM_ID
    if not isinstance(item_id, int) or not 1 <= item_id <= 0xFFFF:
        raise BuildError("the selected item ID must be between 1 and 65535")
    symbols = version_config["symbols"]
    for name in ("gItemsPtr", "sItemUseOnFieldCB"):
        if name not in symbols:
            raise BuildError(f"missing item hook symbol: {name}")

    pointer_slot = parse_address(symbols["gItemsPtr"]["address"], "gItemsPtr") - ROM_BASE
    rom_size = input_rom.stat().st_size
    if pointer_slot < 0 or pointer_slot + 4 > rom_size:
        raise BuildError("gItemsPtr is outside the input ROM")
    with input_rom.open("rb") as rom_file:
        rom_file.seek(pointer_slot)
        item_table = int.from_bytes(rom_file.read(4), "little")
        item_entry = item_table + item_id * ITEM_ENTRY_SIZE
        offset = item_entry - ROM_BASE
        if item_table % 4 or offset < 0 or offset + ITEM_ENTRY_SIZE > rom_size:
            raise BuildError("selected item entry is outside the input ROM or unaligned")
        tre = "TRE_3X" in version_config["defines"]
        if tre and item_id >= symbol_value(version_config, "ITEM_TABLE_COUNT"):
            raise BuildError("the selected item ID is outside this TRE item table")
        rom_file.seek(offset + (4 if tre else 0x0E))
        stored_id = int.from_bytes(rom_file.read(2), "little")
        if stored_id != item_id:
            raise BuildError(
                f"item {item_id} does not match its table entry; "
                "check the selected item ID in build.py and gItemsPtr in rom_offsets.json"
            )
    return item_entry


def render(
    input_rom: Path,
    insert_address: int,
    output_rom: Path,
    menu_entry: int,
    callback_pointers: list[int],
    through_wall_hook: int,
    item_entry: int,
    version_config: dict[str, Any],
) -> None:
    if not ROM_BASE <= insert_address < ROM_BASE + ROM_MAX_SIZE:
        raise BuildError("insert address is outside the 32 MiB GBA ROM range")

    output_rom.parent.mkdir(parents=True, exist_ok=True)
    if output_rom.resolve() == input_rom.resolve():
        raise BuildError("the armips output must not overwrite the input ROM")

    input_value = asm_path(str(input_rom))
    output_value = asm_path(str(output_rom))
    lines = [
        ".gba",
        ".thumb",
        f'.open "{input_value}", "{output_value}", 0x{ROM_BASE:08X}',
        "",
        f".org 0x{insert_address:08X}",
        ".pool",
        f'.importobj "{asm_path(str(LINKED_OUTPUT_PATH))}"',
    ]
    tre = "TRE_3X" in version_config["defines"]
    if item_entry and tre:
        item_type = rom_bytes(input_rom, item_entry + 0x20, 1)[0]
        lines.extend([
            "", f".org 0x{item_entry + 8:08X}",
            ".word ItemUseOutOfBattle_Cheater | 1",
            f".org 0x{item_entry + 0x20:08X}",
            f".byte {(item_type & 0xF0) | 2}",
        ])
        if ITEM_AS_KEY_ITEM:
            pocket = rom_bytes(input_rom, item_entry + 0x1E, 1)[0]
            key_pocket = symbol_value(version_config, "POCKET_KEY_ITEMS")
            lines.extend([f".org 0x{item_entry + 0x1E:08X}", f".byte {(pocket & 7) | (key_pocket << 3)}"])
    elif item_entry:
        lines.extend(
            [
                "",
                "// 使用指定道具后，返回地图并打开修改器界面。",
                f".org 0x{item_entry + 0x1B:08X}",
                ".byte 2",  # ITEM_TYPE_FIELD
                ".word ItemUseOutOfBattle_Cheater | 1",
            ]
        )
        if ITEM_AS_KEY_ITEM:
            pocket = symbol_value(version_config, "POCKET_KEY_ITEMS")
            lines.extend([f".org 0x{item_entry + 0x1A:08X}", f".byte {pocket}"])
    else:
        lines.extend(["", "// 替换退出菜单文字、回调及淡出比较指针。"])
        if menu_entry:
            lines.extend([f".org 0x{menu_entry:08X}", ".word exit_text"])
        for address in callback_pointers:
            lines.extend([f".org 0x{address:08X}", ".word exit_asm | 1"])
    jump = (".byte 0x00, 0x4B, 0x18, 0x47" if tre else
            ".byte 0x1C, 0x00, 0x49, 0x08, 0x47")
    lines.extend([
        "",
        "// 将步行时的碰撞检测转到穿墙处理函数。",
        f".org 0x{through_wall_hook:08X}",
        jump,
        ".word Chuan | 1",
        ".close",
        "",
    ])
    atomic_write_text(ASM_OUTPUT_PATH, "\n".join(lines))


def toolchain() -> tuple[str, str, str, str]:
    if sys.platform != "win32":
        return ("arm-none-eabi-gcc", "arm-none-eabi-as", "arm-none-eabi-ld", "armips")

    bin_dir = TOOLS_DIR / "devkitARM" / "bin"
    gcc = bin_dir / "arm-none-eabi-gcc.exe"
    assembler = bin_dir / "arm-none-eabi-as.exe"
    linker = bin_dir / "arm-none-eabi-ld.exe"
    armips = TOOLS_DIR / "armips" / "armips.exe"
    for tool in (gcc, assembler, linker, armips):
        if not tool.is_file():
            raise BuildError(f"required tool was not found: {tool}")
    return str(gcc), str(assembler), str(linker), str(armips)


def run_command(arguments: list[str]) -> None:
    display_command = subprocess.list2cmdline(arguments)
    print(f"> {display_command}")
    try:
        result = subprocess.run(arguments, cwd=ROOT, check=False)
    except FileNotFoundError as error:
        raise BuildError(f"required tool was not found: {arguments[0]}") from error
    if result.returncode != 0:
        raise BuildError(
            f"command exited with status {result.returncode}: {display_command}"
        )


def load_sources() -> list[tuple[Path, str]]:
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    with SOURCES_PATH.open(encoding="utf-8-sig") as manifest:
        try:
            parser.read_file(manifest)
        except configparser.Error as error:
            raise BuildError(f"invalid source list: {error}") from error
    if parser.sections() != ["sources"] or parser.defaults() or not parser["sources"]:
        raise BuildError(f"{SOURCES_PATH.name}: expected a non-empty [sources] section")

    sources = []
    used_outputs = set()
    for key, entry in parser["sources"].items():
        source = Path(entry)
        label = f"{SOURCES_PATH.name} [sources] {key}"
        if (source.anchor or ".." in source.parts or "\n" in entry
                or source.suffix.lower() not in (".c", ".s", ".asm")):
            raise BuildError(f"{label}: invalid source path: {entry}")
        output = f"build/{source.stem}.o"
        if output.casefold() in used_outputs:
            raise BuildError(f"{label}: duplicate object filename: {output}")
        if not (ROOT / source).is_file():
            raise BuildError(f"{label}: source file was not found: {entry}")
        used_outputs.add(output.casefold())
        sources.append((source, output))
    return sources


def build_outputs(target: str) -> tuple[Path, Path]:
    rom = ROOT / f"{target.lower()}_cheater.gba"
    return rom, rom.with_suffix(".map")


def linked_code_size(map_path: Path) -> int:
    match = re.search(
        r"^\.text\s+0x[0-9A-Fa-f]+\s+0x([0-9A-Fa-f]+)\b",
        map_path.read_text(encoding="utf-8"), re.MULTILINE,
    )
    if match is None or int(match.group(1), 16) == 0:
        raise BuildError("could not determine the linked code size from the map file")
    return int(match.group(1), 16)


def find_free_rom_space(input_rom: Path, size: int) -> int:
    data = input_rom.read_bytes()
    for match in re.finditer(b"\xFF+", data):
        # Match the source injector's word alignment and keep one padding byte
        # before the payload, rather than consuming a preceding data byte.
        offset = (match.start() + 4) & ~3
        if offset >= 0x100 and offset + size <= match.end():
            return ROM_BASE + offset
    raise BuildError(f"no word-aligned 0xFF free space for {size} bytes in {input_rom.name}")


def require_free_rom_space(input_rom: Path, address: int, size: int) -> None:
    if address % 4 or any(value != 0xFF for value in rom_bytes(input_rom, address, size)):
        raise BuildError(f"the linked code would overwrite ROM data at 0x{address:08X}")


def resource_defines(input_rom: Path, config: dict[str, Any]) -> list[str]:
    tre = "TRE_3X" in config["defines"]
    mon_size = symbol_value(config, "MON_DATA_SIZE", 0x64)
    ability_length = symbol_value(config, "ABILITY_NAME_LENGTH") + 1
    move_length = 29 if tre else 13
    if not tre:
        # Same fixed-record detection as the source project's injector. Name
        # lengths must be selected before compilation in this direct-ROM build.
        slot = symbol_value(config, "gMoveNamesPtr")
        names = int.from_bytes(rom_bytes(input_rom, slot, 4), "little")
        data = rom_bytes(input_rom, names, min(600, ROM_BASE + input_rom.stat().st_size - names))
        for size in range(2, 101):
            records = [data[index * size:(index + 1) * size] for index in range(6)]
            if all(len(record) == size and record[0] not in (0, 0xFF) and 0xFF in record for record in records):
                move_length = size
                break
    if not 1 <= mon_size <= 0xFF or not 1 <= ability_length <= 0xFF:
        raise BuildError("rebuild data size or ability name length is outside the supported range")
    return [
        f"-DCHEATER_MON_DATA_SIZE={mon_size}",
        f"-DCHEATER_MOVE_NAME_LENGTH={move_length}",
        f"-DCHEATER_ABILITY_NAME_LENGTH={ability_length}",
    ]


def compile_project(target: str, item_mode: bool = False) -> None:
    if target not in BUILD_TARGETS:
        choices = ", ".join(BUILD_TARGETS)
        raise BuildError(f"unknown build target {target}; expected one of: {choices}")

    version = target
    version_config = load_version(version)

    gcc, assembler, linker, armips = toolchain()
    input_rom = require_input_rom(version, version_config)
    menu_entry = item_entry = 0
    callback_pointers = []
    if item_mode:
        item_entry = read_item_hook(input_rom, version_config)
    else:
        menu_entry, callback_pointers = read_menu_hook(input_rom, version_config)
    through_wall_hook = read_through_wall_hook(input_rom, version_config)
    prepare(version)
    run_command(
        [
            sys.executable,
            "build_text.py",
            "--version",
            version,
            "--language",
            "en" if ENGLISH_RESOURCE else "zh",
            "--output",
            "build/resource_text.c",
        ]
    )
    defines = [target, *version_config["defines"]]
    if ENGLISH_RESOURCE:
        defines.append("ENGLISH_RESOURCE")
    if version_config.get("pokemonDataNotEncrypted", False):
        defines.append("POKEMON_DATA_NOT_ENCRYPTED")
    if item_mode:
        defines.append("ITEM_MODE")
    c_defines = [arg for name in defines for arg in ("-D", name)]
    c_defines.extend(resource_defines(input_rom, version_config))
    asm_defines = [arg for name in defines for arg in ("--defsym", f"{name}=1")]
    sources = load_sources()
    for source, output in sources:
        if source.suffix.lower() in (".s", ".asm"):
            run_command([
                assembler, "-mthumb", *asm_defines, "-c",
                source.as_posix(), "-o", output,
            ])
        else:
            run_command([gcc, *C_FLAGS, *c_defines, "-c", source.as_posix(), "-o", output])

    output_rom, output_map = build_outputs(target)
    temp_rom = BUILD_DIR / output_rom.name
    temp_map = BUILD_DIR / output_map.name

    def link_at(address: int) -> None:
        run_command([
            linker, "-z", "muldefs", "--relocatable", "-Map", temp_map.relative_to(ROOT).as_posix(),
            "--defsym", f"CHEATER_INSERT_ADDRESS=0x{address:08X}",
            "-T", "src/linker.lsc", "-T", LINKER_OUTPUT_PATH.relative_to(ROOT).as_posix(),
            "-o", LINKED_OUTPUT_PATH.relative_to(ROOT).as_posix(),
            *(output for _, output in sources),
        ])

    insert_address = INSERT_ADDRESS
    link_at(insert_address)
    insert_address = find_free_rom_space(input_rom, linked_code_size(temp_map))
    if insert_address != INSERT_ADDRESS:
        link_at(insert_address)
    require_free_rom_space(input_rom, insert_address, linked_code_size(temp_map))
    print(f"Selected ROM free space: 0x{insert_address:08X} (file offset 0x{insert_address - ROM_BASE:08X}).")

    render(input_rom, insert_address, temp_rom, menu_entry, callback_pointers,
           through_wall_hook, item_entry, version_config)
    run_command([armips, ASM_OUTPUT_PATH.relative_to(ROOT).as_posix()])
    temp_rom.replace(output_rom)
    temp_map.replace(output_map)
    print(f"Generated {output_rom.name}.")


def clean() -> None:
    if BUILD_DIR.resolve() != BUILD_DIR or BUILD_DIR.is_symlink():
        raise BuildError("refusing to clean a redirected build directory")
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    for target in BUILD_TARGETS:
        for output in build_outputs(target):
            output.unlink(missing_ok=True)


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target",
        help=(
            "build target (" + ", ".join(BUILD_TARGETS) + ") "
            "or clean"
        ),
    )
    parser.add_argument(
        "--item",
        action="store_true",
        help="open the cheater with the configured field-use item instead of replacing the Exit menu entry",
    )
    return parser


def main() -> int:
    args = create_parser().parse_args()
    target = args.target.upper()
    try:
        if target == "CLEAN":
            clean()
        else:
            compile_project(target, args.item)
    except (BuildError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
