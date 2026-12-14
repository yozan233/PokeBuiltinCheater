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

INSERT_ADDRESS = 0x08F20000

# 模式配置。道具编号以目标 ROM 的道具表为准。
ITEM_ID = 13  # Potion / 伤药
ITEM_AS_KEY_ITEM = False
ITEM_ENTRY_SIZE = 0x2C

ROM_BASE = 0x08000000
ROM_MAX_SIZE = 32 * 1024 * 1024

TOOLS_DIR = ROOT / "tools"
BUILD_DIR = ROOT / "build"
LINKER_OUTPUT_PATH = BUILD_DIR / "rom_offsets.ld"
ASM_OUTPUT_PATH = BUILD_DIR / "insert.asm"
LINKED_OUTPUT_PATH = BUILD_DIR / "linked.o"

BUILD_TARGETS = ("BPEE0", "BPRE0", "AXVE0")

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
    publish = version_config.get("publish")
    defines = version_config.get("defines")
    symbols = version_config.get("symbols")
    if not isinstance(project, str) or not project:
        raise BuildError(f"{version}.project must be a non-empty string")
    if not isinstance(publish, bool):
        raise BuildError(f"{version}.publish must be a boolean")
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
        if not isinstance(symbol.get("thumb"), bool):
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


def require_input_rom(version: str) -> Path:
    input_rom = ROOT / f"{version.lower()}.gba"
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
        if symbol["thumb"]:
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


def read_menu_hook(
    input_rom: Path, version_config: dict[str, Any]
) -> tuple[int, int]:
    hook = version_config.get("menu_hook")
    if not isinstance(hook, dict):
        raise BuildError("menu_hook must be an object in rom_offsets.json")

    symbols = version_config["symbols"]
    for name in ("sStartMenuItems", "HandleStartMenuInput", "StartMenuExitCallback"):
        if name not in symbols:
            raise BuildError(f"missing menu hook symbol: {name}")

    menu_entry = parse_address(symbols["sStartMenuItems"]["address"], "sStartMenuItems")
    menu_entry += parse_address(hook.get("exit_entry_offset"), "menu_hook.exit_entry_offset")
    compare_pointer = parse_address(symbols["HandleStartMenuInput"]["address"], "HandleStartMenuInput")
    compare_pointer += parse_address(
        hook.get("exit_callback_compare_offset"), "menu_hook.exit_callback_compare_offset"
    )
    exit_callback = parse_address(symbols["StartMenuExitCallback"]["address"], "StartMenuExitCallback") | 1

    # 修改菜单前，先核对两处原始引用。新回调仍需调用原退出函数，因此不能全局替换。
    rom_size = input_rom.stat().st_size
    with input_rom.open("rb") as rom_file:
        for address in (menu_entry, compare_pointer):
            size = 8 if address == menu_entry else 4
            offset = address - ROM_BASE
            if address % 4 or offset < 0 or offset + size > rom_size:
                raise BuildError(f"menu hook address is outside the input ROM or unaligned: 0x{address:08X}")
            rom_file.seek(offset + (4 if address == menu_entry else 0))
            callback = int.from_bytes(rom_file.read(4), "little")
            if callback != exit_callback:
                raise BuildError(
                    f"menu hook does not match the input ROM at 0x{address:08X}; "
                    "check the target version and rom_offsets.json"
                )
    return menu_entry, compare_pointer


def read_through_wall_hook(input_rom: Path, version_config: dict[str, Any]) -> int:
    symbols = version_config["symbols"]
    for name in ("PlayerNotOnBikeMoving", "CheckForPlayerAvatarCollision"):
        if name not in symbols:
            raise BuildError(f"missing through-wall hook symbol: {name}")

    # 替换原碰撞检测调用和后续两条用于整理返回值的移位指令，再从 PlayerNotOnBikeMoving + 0x14 继续执行（见 src/Chuan.asm）
    hook_address = parse_address(symbols["PlayerNotOnBikeMoving"]["address"], "PlayerNotOnBikeMoving") + 0x0C
    collision_address = parse_address(
        symbols["CheckForPlayerAvatarCollision"]["address"], "CheckForPlayerAvatarCollision"
    ) & ~1
    offset = hook_address - ROM_BASE
    if hook_address % 4 or offset < 0 or offset + 8 > input_rom.stat().st_size:
        raise BuildError("through-wall hook is outside the input ROM or unaligned")
    with input_rom.open("rb") as rom_file:
        rom_file.seek(offset)
        instructions = rom_file.read(8)

    # 校验 Thumb BL 的调用目标和移位指令，不校验整个 ROM 的校验和。
    first = int.from_bytes(instructions[:2], "little")
    second = int.from_bytes(instructions[2:4], "little")
    displacement = ((first & 0x7FF) << 12) | ((second & 0x7FF) << 1)
    if displacement & 0x400000:
        displacement -= 0x800000
    shifts = b"\x00\x06\x04\x0E" if "EMERALD" in version_config["defines"] else b"\x00\x06\x00\x0E"
    if (
        first & 0xF800 != 0xF000
        or second & 0xF800 != 0xF800
        or hook_address + 4 + displacement != collision_address
        or instructions[4:] != shifts
    ):
        raise BuildError(
            f"through-wall hook does not match the input ROM at 0x{hook_address:08X}; "
            "check the target version and rom_offsets.json"
        )
    return hook_address


def read_item_hook(input_rom: Path, version_config: dict[str, Any]) -> int:
    if not isinstance(ITEM_ID, int) or not 1 <= ITEM_ID <= 0xFFFF:
        raise BuildError("ITEM_ID must be between 1 and 65535")
    symbols = version_config["symbols"]
    for name in ("gItemsPtr", "sItemUseOnFieldCB", "SetUpItemUseOnFieldCallback"):
        if name not in symbols:
            raise BuildError(f"missing item hook symbol: {name}")

    pointer_slot = parse_address(symbols["gItemsPtr"]["address"], "gItemsPtr") - ROM_BASE
    rom_size = input_rom.stat().st_size
    if pointer_slot < 0 or pointer_slot + 4 > rom_size:
        raise BuildError("gItemsPtr is outside the input ROM")
    with input_rom.open("rb") as rom_file:
        rom_file.seek(pointer_slot)
        item_table = int.from_bytes(rom_file.read(4), "little")
        item_entry = item_table + ITEM_ID * ITEM_ENTRY_SIZE
        offset = item_entry - ROM_BASE
        if item_table % 4 or offset < 0 or offset + ITEM_ENTRY_SIZE > rom_size:
            raise BuildError("selected item entry is outside the input ROM or unaligned")
        rom_file.seek(offset + 0x0E)
        stored_id = int.from_bytes(rom_file.read(2), "little")
        if stored_id != ITEM_ID:
            raise BuildError(
                f"item {ITEM_ID} does not match its table entry; "
                "check ITEM_ID in build.py and gItemsPtr in rom_offsets.json"
            )
    return item_entry


def render(
    input_rom: Path,
    insert_address: int,
    output_rom: Path,
    menu_entry: int,
    compare_pointer: int,
    through_wall_hook: int,
    item_entry: int = 0,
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
    if item_entry:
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
            pocket = 2 if input_rom.stem.lower() == "bpre0" else 5
            lines.extend([f".org 0x{item_entry + 0x1A:08X}", f".byte {pocket}"])
    else:
        lines.extend(
            [
                "",
                "// 将「退出」菜单项的文字和 Thumb 回调替换为修改器对应的内容。",
                f".org 0x{menu_entry:08X}",
                ".word exit_text",
                ".word exit_asm | 1",
                "",
                "// 让新回调和原退出回调一样，不触发菜单自带的淡出。",
                f".org 0x{compare_pointer:08X}",
                ".word exit_asm | 1",
            ]
        )
    lines.extend([
        "",
        "// 将步行时的碰撞检测转到穿墙处理函数。",
        f".org 0x{through_wall_hook:08X}",
        ".byte 0x00, 0x49, 0x08, 0x47",  # Thumb: ldr r1, [pc, #0]; bx r1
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


def compile_project(target: str, item_mode: bool = False) -> None:
    if target not in BUILD_TARGETS:
        choices = ", ".join(BUILD_TARGETS)
        raise BuildError(f"unknown build target {target}; expected one of: {choices}")

    version = target
    version_config = load_version(version)
    if not version_config["publish"]:
        raise BuildError(f"{version} is available for linking but is not a publish version")

    gcc, assembler, linker, armips = toolchain()
    input_rom = require_input_rom(version)
    menu_entry = compare_pointer = item_entry = 0
    if item_mode:
        item_entry = read_item_hook(input_rom, version_config)
    else:
        menu_entry, compare_pointer = read_menu_hook(input_rom, version_config)
    through_wall_hook = read_through_wall_hook(input_rom, version_config)
    prepare(version)
    run_command(
        [
            sys.executable,
            "build_text.py",
            "--version",
            version,
            "--output",
            "build/resource_text.c",
        ]
    )
    defines = [target, *version_config["defines"]]
    if item_mode:
        defines.append("ITEM_MODE")
    c_defines = [arg for name in defines for arg in ("-D", name)]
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
    run_command([
        linker, "-z", "muldefs", "--relocatable", "-Map", temp_map.relative_to(ROOT).as_posix(),
        "--defsym", f"CHEATER_INSERT_ADDRESS=0x{INSERT_ADDRESS:08X}",
        "-T", "src/linker.lsc", "-T", LINKER_OUTPUT_PATH.relative_to(ROOT).as_posix(),
        "-o", LINKED_OUTPUT_PATH.relative_to(ROOT).as_posix(),
        *(output for _, output in sources),
    ])

    render(input_rom, INSERT_ADDRESS, temp_rom, menu_entry, compare_pointer, through_wall_hook, item_entry)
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
        nargs="?",
        default="BPEE0",
        help=(
            "build target (BPEE0, BPRE0, AXVE0) "
            "or all/clean; default: BPEE0"
        ),
    )
    parser.add_argument(
        "--item",
        action="store_true",
        help="open the cheater with the field-use item selected by ITEM_ID instead of replacing the Exit menu entry",
    )
    return parser


def main() -> int:
    args = create_parser().parse_args()
    target = args.target.upper()
    try:
        if target == "CLEAN":
            clean()
        elif target == "ALL":
            for build_target in BUILD_TARGETS:
                compile_project(build_target, args.item)
        else:
            compile_project(target, args.item)
    except (BuildError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
