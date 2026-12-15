"""Bounded ARM7TDMI Thumb execution for ROM offset discovery.

Tracks instruction and memory behavior for register-based searches.
ROM writes stay in a private overlay. Unknown opcodes,
ARM state, BIOS calls, and invalid branches fail closed instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from thumb import NotFound, ROM_BASE, ROM_SIZE, Rom


MASK = 0xFFFFFFFF
STACK_TOP = 0x03007F00


def signed(value: int, bits: int) -> int:
    sign = 1 << (bits - 1)
    return (value ^ sign) - sign


@dataclass(frozen=True)
class CallState:
    site: int  # ROM file offset
    target: int  # ROM file offset
    registers: tuple[int, ...]


class ThumbEmulator:
    def __init__(self, rom: Rom):
        self.rom = rom
        self.registers = [0] * 16
        self.registers[13] = STACK_TOP
        self.memory: dict[int, int] = {}
        self.n = self.z = self.c = self.v = False

    def read_register(self, register: int) -> int:
        if register == 15:
            return (self.registers[15] + 4) & MASK
        return self.registers[register]

    def write_register(self, register: int, value: int) -> None:
        self.registers[register] = value & MASK

    def _rom_offset(self, address: int) -> int:
        if 0x08000000 <= address < 0x0E000000:
            offset = address & (ROM_SIZE - 1)
            if self.rom.valid(offset):
                return offset
        raise NotFound(f"模拟执行访问无效 ROM 地址：{address:#x}")

    def read_u8(self, address: int) -> int:
        address &= MASK
        if address >= ROM_BASE:
            offset = self._rom_offset(address)
            return self.memory.get(ROM_BASE + offset, self.rom.data[offset])
        if 0x02000000 <= address < 0x04000000:
            return self.memory.get(address, 0)
        raise NotFound(f"模拟执行访问无效内存地址：{address:#x}")

    def write_u8(self, address: int, value: int) -> None:
        address &= MASK
        if address >= ROM_BASE:
            address = ROM_BASE + self._rom_offset(address)
        elif not 0x02000000 <= address < 0x04000000:
            raise NotFound(f"模拟执行写入无效内存地址：{address:#x}")
        self.memory[address] = value & 0xFF

    def read_u16(self, address: int) -> int:
        return self.read_u8(address) | self.read_u8(address + 1) << 8

    def read_u32(self, address: int) -> int:
        aligned = address & ~3
        value = sum(self.read_u8(aligned + index) << (index * 8) for index in range(4))
        shift = (address & 3) * 8
        return ((value >> shift) | (value << (32 - shift))) & MASK if shift else value

    def write_u16(self, address: int, value: int) -> None:
        if address & 1:
            raise NotFound(f"模拟执行非对齐半字写入：{address:#x}")
        for index in range(2):
            self.write_u8(address + index, value >> (index * 8))

    def write_u32(self, address: int, value: int) -> None:
        if address & 3:
            raise NotFound(f"模拟执行非对齐字写入：{address:#x}")
        for index in range(4):
            self.write_u8(address + index, value >> (index * 8))

    def write_bytes(self, address: int, values: bytes) -> None:
        for index, value in enumerate(values):
            self.write_u8(address + index, value)

    def _nz(self, result: int) -> int:
        result &= MASK
        self.n = bool(result & 0x80000000)
        self.z = result == 0
        return result

    def _add(self, left: int, right: int, carry: int = 0) -> int:
        total = left + right + carry
        result = self._nz(total)
        self.c = total > MASK
        self.v = bool((~(left ^ right) & (left ^ result)) & 0x80000000)
        return result

    def _sub(self, left: int, right: int, borrow: int = 0) -> int:
        result = self._nz(left - right - borrow)
        self.c = left >= right + borrow
        self.v = bool(((left ^ right) & (left ^ result)) & 0x80000000)
        return result

    def _shift(self, value: int, kind: int, amount: int, immediate: bool) -> int:
        value &= MASK
        if immediate and kind in (1, 2) and amount == 0:
            amount = 32
        if amount == 0:
            return self._nz(value)
        if kind == 0:  # LSL
            self.c = bool((value >> (32 - amount)) & 1) if amount <= 32 else False
            result = value << amount if amount < 32 else 0
        elif kind == 1:  # LSR
            self.c = bool((value >> (amount - 1)) & 1) if amount <= 32 else False
            result = value >> amount if amount < 32 else 0
        elif kind == 2:  # ASR
            self.c = bool((value >> (min(amount, 32) - 1)) & 1)
            result = signed(value, 32) >> min(amount, 32)
        else:  # ROR
            rotation = amount & 31
            result = (value >> rotation | value << (32 - rotation)) & MASK if rotation else value
            self.c = bool((result >> 31) & 1)
        return self._nz(result)

    def _condition(self, condition: int) -> bool:
        return (
            (self.z, not self.z, self.c, not self.c, self.n, not self.n,
             self.v, not self.v, self.c and not self.z, not self.c or self.z,
             self.n == self.v, self.n != self.v,
             not self.z and self.n == self.v, self.z or self.n != self.v)
        )[condition]

    def _branch(self, address: int) -> None:
        if address & 1:
            raise NotFound(f"模拟执行跳到非对齐 Thumb 地址：{address:#x}")
        self._rom_offset(address)
        self.registers[15] = address

    def run_until_call(self, start: int, limit: int = 1000) -> CallState:
        if not self.rom.valid(start, 2) or start & 1:
            raise NotFound(f"模拟执行起点无效：{start:#x}")
        self.registers[15] = ROM_BASE + start
        for _ in range(limit):
            pc = self.registers[15]
            op = self.read_u16(pc)
            if op & 0xF800 == 0xF000:
                suffix = self.read_u16(pc + 2)
                if suffix & 0xF800 != 0xF800:
                    raise NotFound(f"模拟执行遇到无效 BL：{pc:#x}")
                displacement = signed(((op & 0x7FF) << 12) | ((suffix & 0x7FF) << 1), 23)
                target = self._rom_offset((pc + 4 + displacement) & MASK)
                return CallState(self._rom_offset(pc), target, tuple(self.registers))
            self.step()
        raise NotFound(f"模拟执行 {limit} 条指令后仍未遇到 BL")

    def run(self, start: int, limit: int = 1000,
            before_instruction: Callable[[ThumbEmulator], bool] | None = None) -> None:
        """Execute until the observer returns False or the instruction limit is hit."""
        if not self.rom.valid(start, 2) or start & 1:
            raise NotFound(f"模拟执行起点无效：{start:#x}")
        self.registers[15] = ROM_BASE + start
        for _ in range(limit):
            if before_instruction is not None and not before_instruction(self):
                return
            self.step()
        raise NotFound(f"模拟执行达到 {limit} 条指令上限")

    def step(self) -> None:
        pc = self.registers[15]
        op = self.read_u16(pc)
        next_pc = pc + 2
        r = self.registers
        rd, rs = op & 7, (op >> 3) & 7

        if op & 0xF800 == 0xF000:  # Thumb BL pair
            suffix = self.read_u16(pc + 2)
            if suffix & 0xF800 != 0xF800:
                raise NotFound(f"无效 BL 指令：{pc:#x}")
            displacement = signed(((op & 0x7FF) << 12) | ((suffix & 0x7FF) << 1), 23)
            r[14] = (pc + 4) | 1
            next_pc = pc + 4 + displacement
        elif op & 0xE000 == 0x0000:
            if op & 0x1800 == 0x1800:  # ADD/SUB register or 3-bit immediate
                right = (op >> 6) & 7
                if not op & 0x0400:
                    right = r[right]
                r[rd] = self._sub(r[rs], right) if op & 0x0200 else self._add(r[rs], right)
            else:  # LSL/LSR/ASR immediate
                r[rd] = self._shift(r[rs], (op >> 11) & 3, (op >> 6) & 31, True)
        elif op & 0xE000 == 0x2000:  # MOV/CMP/ADD/SUB immediate
            register, immediate = (op >> 8) & 7, op & 0xFF
            operation = (op >> 11) & 3
            if operation == 0:
                r[register] = self._nz(immediate)
            elif operation == 1:
                self._sub(r[register], immediate)
            elif operation == 2:
                r[register] = self._add(r[register], immediate)
            else:
                r[register] = self._sub(r[register], immediate)
        elif op & 0xFC00 == 0x4000:  # ALU register operations
            value, operation = r[rs], (op >> 6) & 15
            if operation in (0, 1, 12, 14, 15):
                if operation == 0:
                    result = r[rd] & value
                elif operation == 1:
                    result = r[rd] ^ value
                elif operation == 12:
                    result = r[rd] | value
                elif operation == 14:
                    result = r[rd] & ~value
                else:
                    result = ~value
                r[rd] = self._nz(result)
            elif operation in (2, 3, 4, 7):
                r[rd] = self._shift(r[rd], {2: 0, 3: 1, 4: 2, 7: 3}[operation], value & 0xFF, False)
            elif operation == 5:
                r[rd] = self._add(r[rd], value, int(self.c))
            elif operation == 6:
                r[rd] = self._sub(r[rd], value, int(not self.c))
            elif operation == 8:
                self._nz(r[rd] & value)
            elif operation == 9:
                r[rd] = self._sub(0, value)
            elif operation == 10:
                self._sub(r[rd], value)
            elif operation == 11:
                self._add(r[rd], value)
            elif operation == 13:
                r[rd] = self._nz(r[rd] * value)
        elif op & 0xFC00 == 0x4400:  # high register ADD/CMP/MOV/BX
            dest = (op & 7) | ((op >> 4) & 8)
            source = (op >> 3) & 15
            operation = (op >> 8) & 3
            if operation == 0:
                r[dest] = (self.read_register(dest) + self.read_register(source)) & MASK
                if dest == 15:
                    next_pc = r[dest] & ~1
            elif operation == 1:
                self._sub(self.read_register(dest), self.read_register(source))
            elif operation == 2:
                r[dest] = self.read_register(source)
                if dest == 15:
                    next_pc = r[dest] & ~1
            else:
                if op & 0x0080:
                    raise NotFound(f"模拟执行遇到 ARM7TDMI 不支持的 BLX：{pc:#x}")
                next_pc = self.read_register(source)
                if not next_pc & 1:
                    raise NotFound(f"模拟执行遇到 ARM 状态 BX：{pc:#x}")
                next_pc &= ~1
        elif op & 0xF800 == 0x4800:  # PC-relative literal LDR
            r[(op >> 8) & 7] = self.read_u32(((pc + 4) & ~3) + ((op & 0xFF) << 2))
        elif op & 0xF000 == 0x5000:  # register offset loads/stores
            address = (r[rs] + r[(op >> 6) & 7]) & MASK
            operation = (op >> 9) & 7
            if operation == 0:
                self.write_u32(address, r[rd])
            elif operation == 1:
                self.write_u16(address, r[rd])
            elif operation == 2:
                self.write_u8(address, r[rd])
            elif operation == 3:
                r[rd] = signed(self.read_u8(address), 8) & MASK
            elif operation == 4:
                r[rd] = self.read_u32(address)
            elif operation == 5:
                r[rd] = self.read_u16(address)
            elif operation == 6:
                r[rd] = self.read_u8(address)
            else:
                r[rd] = signed(self.read_u16(address), 16) & MASK
        elif op & 0xE000 == 0x6000:  # word/byte immediate loads/stores
            byte = bool(op & 0x1000)
            width = 1 if byte else 4
            address = (r[rs] + ((op >> 6) & 31) * width) & MASK
            if op & 0x0800:
                r[rd] = self.read_u8(address) if byte else self.read_u32(address)
            elif byte:
                self.write_u8(address, r[rd])
            else:
                self.write_u32(address, r[rd])
        elif op & 0xF000 == 0x8000:  # halfword immediate loads/stores
            address = (r[rs] + (((op >> 6) & 31) << 1)) & MASK
            if op & 0x0800:
                r[rd] = self.read_u16(address)
            else:
                self.write_u16(address, r[rd])
        elif op & 0xF000 == 0x9000:  # SP-relative word loads/stores
            address = (r[13] + ((op & 0xFF) << 2)) & MASK
            if op & 0x0800:
                r[(op >> 8) & 7] = self.read_u32(address)
            else:
                self.write_u32(address, r[(op >> 8) & 7])
        elif op & 0xF000 == 0xA000:  # ADR / ADD Rd, SP
            base = r[13] if op & 0x0800 else (pc + 4) & ~3
            r[(op >> 8) & 7] = (base + ((op & 0xFF) << 2)) & MASK
        elif op & 0xFF00 == 0xB000:  # ADD/SUB SP
            amount = (op & 0x7F) << 2
            r[13] = (r[13] - amount if op & 0x80 else r[13] + amount) & MASK
        elif op & 0xFE00 == 0xB400:  # PUSH
            selected = [index for index in range(8) if op & (1 << index)]
            if op & 0x100:
                selected.append(14)
            base = r[13] - len(selected) * 4
            for index, register in enumerate(selected):
                self.write_u32(base + index * 4, r[register])
            r[13] = base & MASK
        elif op & 0xFE00 == 0xBC00:  # POP
            selected = [index for index in range(8) if op & (1 << index)]
            if op & 0x100:
                selected.append(15)
            base = r[13]
            for index, register in enumerate(selected):
                value = self.read_u32(base + index * 4)
                if register == 15:
                    if not value & 1:
                        raise NotFound(f"模拟执行 POP 返回非 Thumb 地址：{value:#x}")
                    next_pc = value & ~1
                else:
                    r[register] = value
            r[13] = (base + len(selected) * 4) & MASK
        elif op & 0xF000 == 0xC000:  # STMIA / LDMIA
            base_register = (op >> 8) & 7
            selected = [index for index in range(8) if op & (1 << index)]
            address = r[base_register]
            for register in selected:
                if op & 0x0800:
                    r[register] = self.read_u32(address)
                else:
                    self.write_u32(address, r[register])
                address += 4
            if not (op & 0x0800 and base_register in selected):
                r[base_register] = address & MASK
        elif op & 0xF000 == 0xD000:  # conditional branch / SWI
            condition = (op >> 8) & 15
            if condition >= 14:
                raise NotFound(f"模拟执行遇到不支持的 SWI 或无效条件：{pc:#x}")
            if self._condition(condition):
                next_pc = pc + 4 + (signed(op & 0xFF, 8) << 1)
        elif op & 0xF800 == 0xE000:  # unconditional branch
            next_pc = pc + 4 + (signed(op & 0x7FF, 11) << 1)
        else:
            raise NotFound(f"模拟执行遇到不支持的 Thumb 指令 {op:#06x}：{pc:#x}")

        self._branch(next_pc & MASK)
