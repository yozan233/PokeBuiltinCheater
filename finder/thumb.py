"""Small, read-only GBA Thumb helpers used by the ROM offset finder.

This decodes only the instructions needed for reference tracing. It is not a
general disassembler or an emulator.
"""

from __future__ import annotations

from dataclasses import dataclass


ROM_BASE = 0x08000000
ROM_SIZE = 0x02000000


class NotFound(Exception):
    """A lookup is absent, ambiguous, or outside the supported ROM layout."""


@dataclass(frozen=True)
class Reference:
    value: int
    site: int
    literal: int = -1


class Rom:
    def __init__(self, data: bytes):
        if len(data) < 0xC0 or len(data) > ROM_SIZE:
            raise ValueError("expected a GBA ROM of at most 32 MiB")
        self.data = data

    def valid(self, offset: int, size: int = 1) -> bool:
        return 0 <= offset and offset + size <= len(self.data)

    def u16(self, offset: int) -> int:
        if not self.valid(offset, 2):
            raise NotFound(f"半字地址超出 ROM 范围：{offset:#x}")
        return int.from_bytes(self.data[offset : offset + 2], "little")

    def u32(self, offset: int) -> int:
        if not self.valid(offset, 4):
            raise NotFound(f"字地址超出 ROM 范围：{offset:#x}")
        return int.from_bytes(self.data[offset : offset + 4], "little")

    def offset(self, pointer: int) -> int:
        # Game Pak mirrors 0x08-0x0D address the same 32 MiB ROM.
        if 0x08000000 <= pointer < 0x0E000000:
            result = pointer & (ROM_SIZE - 1)
            if self.valid(result):
                return result
        raise NotFound(f"ROM 指针无效：{pointer:#x}")

    def pointer_at(self, offset: int, thumb: bool = False) -> int:
        pointer = self.u32(offset)
        if thumb and not pointer & 1:
            raise NotFound(f"{offset:#x} 处不是 Thumb 指针")
        result = self.offset(pointer)
        return result - 1 if thumb else result

    def refs(self, target: int, start: int = 0) -> list[int]:
        if not self.valid(target):
            raise NotFound(f"目标地址超出 ROM 范围：{target:#x}")
        needle = (ROM_BASE + target).to_bytes(4, "little")
        matches = []
        pos = max(0, start)
        while (pos := self.data.find(needle, pos)) >= 0:
            matches.append(pos)
            pos += 1
        return matches

    def unique_ref(self, target: int, start: int = 0) -> int:
        matches = self.refs(target, start)
        if len(matches) != 1:
            raise NotFound(
                f"指向 {target:#x} 的指针有 {len(matches)} 处，无法唯一定位"
            )
        return matches[0]

    def pattern(self, pattern: str) -> int:
        """Match Java RomByteArray tokens: hex, ??, fn, and pp."""
        tokens = [pattern[i : i + 2].lower() for i in range(0, len(pattern), 2)]
        if len(pattern) % 2 or not tokens or tokens[0] in {"??", "fn", "pp"}:
            raise ValueError(f"不支持的特征格式：{pattern}")
        runs: list[tuple[int, bytes]] = []
        start = 0
        while start < len(tokens):
            if tokens[start] in {"??", "fn", "pp"}:
                start += 1
                continue
            end = start
            while end < len(tokens) and tokens[end] not in {"??", "fn", "pp"}:
                end += 1
            runs.append((start, bytes.fromhex("".join(tokens[start:end]))))
            start = end
        anchor_index, anchor_bytes = max(runs, key=lambda run: len(run[1]))
        matches = []
        pos = 0
        while (pos := self.data.find(anchor_bytes, pos)) >= 0:
            candidate = pos - anchor_index
            if self.valid(candidate, len(tokens)):
                if all(
                    token == "??"
                    or (token == "pp" and 8 <= self.data[candidate + i] <= 13)
                    or (token == "fn" and self.data[candidate + i] & 1 == 1)
                    or (token not in {"??", "pp", "fn"} and self.data[candidate + i] == int(token, 16))
                    for i, token in enumerate(tokens)
                ):
                    matches.append(candidate)
            pos += 1
        if len(matches) != 1:
            raise NotFound(f"特征 {pattern} 有 {len(matches)} 处匹配，无法唯一定位")
        return matches[0]

    def function_before(self, anchor: int) -> int:
        if not self.valid(anchor):
            raise NotFound(f"函数引用超出 ROM 范围：{anchor:#x}")
        for pos in range(anchor & ~1, max(0, anchor - 0x4000), -2):
            if self.u16(pos) & 0xFF00 == 0xB500:  # push {..., lr}
                return pos
        raise NotFound(f"{anchor:#x} 附近未找到前置的 push {{..., lr}}")

    def next_function(self, start: int, number: int = 1) -> int:
        if number < 1:
            raise ValueError("序号必须为正数")
        count = 0
        for pos in range((start + 2) & ~1, min(len(self.data) - 1, start + 0x8000), 2):
            if self.u16(pos) & 0xFF00 == 0xB500:
                count += 1
                if count == number:
                    return pos
        raise NotFound(f"在 {start:#x} 之后未找到第 {number} 个函数")

    def instructions(self, start: int):
        if start & 1 or not self.valid(start, 2):
            raise NotFound(f"Thumb 起始地址无效：{start:#x}")
        limit = min(len(self.data) - 1, start + 10000)
        pos = start
        while pos < limit:
            first = self.u16(pos)
            if first & 0xF800 == 0xF000 and self.valid(pos, 4):
                second = self.u16(pos + 2)
                if second & 0xF800 == 0xF800:
                    displacement = ((first & 0x7FF) << 12) | ((second & 0x7FF) << 1)
                    if displacement & 0x400000:
                        displacement -= 0x800000
                    address = ROM_BASE + pos + 4 + displacement
                    try:
                        target = self.offset(address)
                    except NotFound:
                        target = -1
                    yield pos, "bl", target, -1
                    pos += 4
                    continue
            if first & 0xF800 == 0x4800:  # ldr Rd, [pc, #imm]
                literal = ((pos + 4) & ~3) + ((first & 0xFF) << 2)
                value = self.u32(literal) if self.valid(literal, 4) else -1
                yield pos, "ldr", value, literal
            elif first & 0xFF00 == 0xBD00 or first & 0xFF87 == 0x4700:  # pop {..., pc}; bx Rm
                yield pos, "end", -1, -1
                return
            else:
                yield pos, "other", -1, -1
            pos += 2
        raise NotFound(f"从 {start:#x} 开始扫描函数时超过长度限制")

    def call(self, start: int, number: int = 1) -> Reference:
        count = 0
        for pos, kind, value, _ in self.instructions(start):
            if kind == "bl":
                count += 1
                if count == number:
                    if not self.valid(value, 2):
                        raise NotFound(f"{pos:#x} 处的调用目标超出 ROM 范围")
                    return Reference(value, pos)
        raise NotFound(f"在 {start:#x} 之后未找到第 {number} 个函数调用")

    def literal(self, start: int, kind: str, number: int = 1) -> Reference:
        count = 0
        for pos, instruction, value, literal in self.instructions(start):
            if instruction != "ldr":
                continue
            is_ram = 0x02000000 < value < 0x04000000
            is_rom = 0x08000000 < value < 0x0A000000
            if (kind == "ram" and is_ram) or (kind == "rom" and is_rom):
                count += 1
                if count == number:
                    return Reference(value if is_ram else self.offset(value), pos, literal)
        raise NotFound(f"在 {start:#x} 之后未找到第 {number} 个 {kind.upper()} 常量地址")

    def callback(self, start: int) -> Reference:
        for pos, instruction, value, literal in self.instructions(start):
            if instruction == "ldr" and 0x08000000 < value < 0x0A000000 and value & 1:
                return Reference(self.offset(value) - 1, pos, literal)
        raise NotFound(f"在 {start:#x} 之后未找到 Thumb 回调")
