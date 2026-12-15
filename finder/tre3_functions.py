"""Bounded, independent TRE function discovery.

Rules execute only when the finder is explicitly run. All probe memory is
private; unsupported instructions, calls and ambiguous results fail closed.
These recognize ABI candidates, not a complete Pokemon/save compatibility.
"""

from __future__ import annotations

from collections import Counter

from emulator import CallState, STACK_TOP, ThumbEmulator, signed
from thumb import NotFound, ROM_BASE, Rom

MON = 0x02010000
DATA = 0x02011000
SOURCE = 0x02012000
DEST = 0x02013000
RETURN = ROM_BASE + 0xC0
MAX_CANDIDATES = 16384
# The current cheater ABI from src/header/get_attr.h; a changed ABI must fail.
PARTY_FIELDS = {0x37: 4, 0x38: 1, 0x40: 1, **{field: 2 for field in range(0x39, 0x40)}}
# Observed expansion ABI; evidence only until the cheater's field IDs are adapted.
TRE_PARTY_FIELDS = {1: 4, 0x3C: 1, 0x43: 1, 0x0A: 2,
                    **{field: 2 for field in range(0x3D, 0x43)}}


class Probe(ThumbEmulator):
    def __init__(self, rom: Rom):
        super().__init__(rom)
        self.mon_reads: set[int] = set()
        self.mon_writes: set[int] = set()
        self.data_reads: set[int] = set()
        self.writes: set[int] = set()
        self.track = False
        self.registers[14] = RETURN | 1

    def allowed(self, address: int) -> bool:
        return (any(base <= address < base + 0x100 for base in (MON, DATA, SOURCE, DEST))
                or STACK_TOP - 0x1000 <= address < STACK_TOP + 4)

    def read_u8(self, address: int) -> int:
        if address < ROM_BASE and not self.allowed(address):
            raise NotFound(f"行为分析访问未初始化的 RAM：{address:#x}")
        if self.track and MON <= address < MON + 0x100:
            self.mon_reads.add(address - MON)
        if self.track and DATA <= address < DATA + 0x100:
            self.data_reads.add(address - DATA)
        return super().read_u8(address)

    def write_u8(self, address: int, value: int) -> None:
        if not self.allowed(address):
            raise NotFound(f"行为分析试图写入探针范围外：{address:#x}")
        if self.track:
            self.writes.add(address)
            if MON <= address < MON + 0x100:
                self.mon_writes.add(address - MON)
        super().write_u8(address, value)


def call_at(cpu: Probe) -> CallState | None:
    pc = cpu.registers[15]
    op = cpu.read_u16(pc)
    if op & 0xF800 != 0xF000:
        return None
    suffix = cpu.read_u16(pc + 2)
    if suffix & 0xF800 != 0xF800:
        raise NotFound("行为分析遇到无效 BL")
    delta = signed(((op & 0x7FF) << 12) | ((suffix & 0x7FF) << 1), 23)
    return CallState(cpu.rom.offset(pc), cpu.rom.offset(pc + 4 + delta),
                     tuple(cpu.registers))


def bios_copy(cpu: Probe) -> bool:
    if cpu.read_u16(cpu.registers[15]) != 0xDF0B:
        return False
    src, dst, flags = cpu.registers[:3]
    if flags != 0x04000002 or src != SOURCE or not STACK_TOP - 0x1000 <= dst <= STACK_TOP - 8:
        raise NotFound("仅支持解压分派器复制八字节头的 CpuSet")
    cpu.write_bytes(dst, bytes(cpu.read_u8(src + i) for i in range(8)))
    cpu.registers[15] += 2
    return True


def trace(cpu: Probe, start: int, *, header_copy: bool = False,
          resume: bool = False) -> CallState | None:
    if not resume:
        cpu.registers[15] = ROM_BASE + start
    for _ in range(512):
        pc = cpu.registers[15]
        if pc == RETURN:
            return None
        if not ROM_BASE + start <= pc < ROM_BASE + start + 0x1000:
            raise NotFound("行为分析离开有界函数范围")
        call = call_at(cpu)
        if call is not None:
            if header_copy:
                src, dst, flags = call.registers[:3]
                stub = cpu.rom.data[call.target:call.target + 8]
                if (src == SOURCE and flags == 0x04000002
                        and STACK_TOP - 0x1000 <= dst <= STACK_TOP - 8
                        and stub[:4] == b"\x0B\xDF\x70\x47"):
                    cpu.write_bytes(dst, bytes(cpu.read_u8(src + i) for i in range(8)))
                    cpu.registers[14] = (pc + 4) | 1
                    cpu.registers[15] = pc + 4
                    continue
            return call
        if header_copy and bios_copy(cpu):
            continue
        cpu.step()
    raise NotFound("行为分析达到 512 条指令上限")


def entries_near_constants(r: Rom, constants: tuple[int, ...]) -> set[int]:
    candidates = set()
    for value in constants:
        for base in (0x2800, 0x3800):  # CMP / SUB immediate
            for register in range(8):
                needle = (base | register << 8 | value).to_bytes(2, "little")
                position = 0
                while (position := r.data.find(needle, position)) >= 0:
                    if position % 2 == 0:
                        # Do not associate a data literal with a faraway prologue.
                        for entry in range(position, max(-1, position - 0xA0), -2):
                            if r.u16(entry) & 0xFF00 == 0xB500:
                                candidates.add(entry)
                                break
                    position += 1
                    if len(candidates) > MAX_CANDIDATES:
                        raise NotFound("函数候选超过 16384，拒绝截断后猜测唯一结果")
    return candidates


def mon_probe(r: Rom, field: int, seed: int) -> tuple[Probe, bytes]:
    cpu = Probe(r)
    initial = bytes((index * 73 + seed) & 255 for index in range(0x100))
    cpu.write_bytes(MON, initial)
    cpu.write_bytes(DATA, bytes((i * 73 + seed + 11) & 255 for i in range(4)))
    cpu.registers[:3] = [MON, field, DATA]
    cpu.track = True
    return cpu, initial


def box_fallback(r: Rom, entry: int) -> int:
    targets = set()
    for field in (0, 2, 0xFF):
        cpu, _ = mon_probe(r, field, 37)
        call = trace(cpu, entry)
        if call is None or call.registers[:3] != (MON, field, DATA) or cpu.mon_writes:
            raise NotFound("三个 Box 字段没有保持 r0/r1/r2 的共同回退调用")
        if not r.valid(call.target, 2) or r.u16(call.target) & 0xFF00 != 0xB500:
            raise NotFound("Box 回退目标不是受支持的 Thumb 函数入口")
        targets.add(call.target)
    if len(targets) != 1 or entry in targets:
        raise NotFound("Box 回退调用目标不唯一或递归")
    return targets.pop()


def getter_profile(r: Rom, entry: int, fields: dict[int, int] | None = None) -> tuple[dict[int, int], int]:
    fields = PARTY_FIELDS if fields is None else fields
    offsets = {}
    for field, width in fields.items():
        for seed in (37, 91):
            cpu, initial = mon_probe(r, field, seed)
            if trace(cpu, entry) is not None or cpu.mon_writes:
                raise NotFound("队伍字段 getter 有额外调用或写入")
            reads = sorted(cpu.mon_reads)
            if len(reads) != width or reads != list(range(reads[0], reads[0] + width)):
                raise NotFound("队伍字段读取宽度或范围不唯一")
            offset = reads[0]
            if cpu.registers[0] != int.from_bytes(initial[offset:offset + width], "little"):
                raise NotFound("getter 返回值与队伍字段不一致")
            if field in offsets and offsets[field] != offset:
                raise NotFound("getter 两组输入得到不同的字段偏移")
            offsets[field] = offset
    status_field, level_field, mail_field, *stat_fields = fields
    status = offsets[status_field]
    expected = {status_field: status, level_field: status + 4, mail_field: status + 5,
                **{field: status + 6 + index * 2 for index, field in enumerate(stat_fields)}}
    if status < 0x20 or status % 4 or offsets != expected:
        raise NotFound("队伍字段排列与当前作弊器 ABI 不匹配")
    return offsets, box_fallback(r, entry)


def setter_profile(r: Rom, entry: int, offsets: dict[int, int],
                   fields: dict[int, int] | None = None) -> int:
    fallback = box_fallback(r, entry)
    for field, width in (PARTY_FIELDS if fields is None else fields).items():
        for seed in (37, 91):
            cpu, initial = mon_probe(r, field, seed)
            call = trace(cpu, entry)
            if call is not None and (call.target != fallback or call.registers[0] != MON):
                raise NotFound("setter 字段有未知的额外调用")
            offset = offsets[field]
            if cpu.mon_writes != set(range(offset, offset + width)):
                raise NotFound("setter 写入范围与 getter 字段不一致")
            if cpu.data_reads != set(range(width)):
                raise NotFound("setter 的 r2 数据读取宽度不匹配")
            expected = bytes((i * 73 + seed + 11) & 255 for i in range(width))
            actual = bytes(cpu.memory.get(MON + offset + i, initial[offset + i]) for i in range(width))
            if actual != expected:
                raise NotFound("setter 没有按字段宽度复制两组 r2 数据")
    return fallback


def rejection_kind(reason: str) -> str:
    if "不支持" in reason or "ARM 状态" in reason or "SWI" in reason:
        return "unsupported_instruction"
    if "有界函数" in reason or "上限" in reason:
        return "analysis_limit"
    if "RAM" in reason or "内存" in reason or "范围外" in reason or "ROM" in reason:
        return "invalid_memory"
    return "behavior_mismatch"



def menu_index_references(r: Rom, table: int, exit_index: int) -> list[dict]:
    """Prove index * 8 callback reads from a table or an enclosing constant struct."""
    found = []
    for bias in (0, 4, 8, 12, 16):
        if table < bias:
            continue
        for literal in r.refs(table - bias):
            if literal % 4:
                continue
            for site in range(max(0, literal - 1024), literal, 2):
                op = r.u16(site)
                if op & 0xF800 != 0x4800 or ((site + 4) & ~3) + (op & 255) * 4 != literal:
                    continue
                accesses = []
                for index in (0, 1, exit_index):
                    cpu = Probe(r)
                    cpu.registers[:13] = [index] * 13
                    cpu.registers[15] = ROM_BASE + site
                    matched = False
                    for _ in range(16):
                        pc = cpu.registers[15]
                        insn = cpu.read_u16(pc)
                        if insn & 0xF800 == 0x6800:
                            base = cpu.registers[(insn >> 3) & 7]
                            address = base + ((insn >> 6) & 31) * 4
                            if address == ROM_BASE + table + index * 8 + 4:
                                accesses.append(cpu.rom.offset(pc))
                                matched = True
                                break
                        # Only straight-line address calculation; never guess a branch/call.
                        if (insn & 0xF000 in (0xD000, 0xE000, 0xF000)
                                or insn & 0xFF00 in (0x4700, 0xBD00)):
                            break
                        try:
                            cpu.step()
                        except NotFound:
                            break
                    if not matched:
                        break
                if len(accesses) == 3 and len(set(accesses)) == 1:
                    found.append({"literal": f"0x{ROM_BASE + literal:08X}",
                                  "instruction": f"0x{ROM_BASE + accesses[0]:08X}",
                                  "baseBias": bias, "indices": [0, 1, exit_index]})
    return found



# Header fields observed in TRE Box getter/setter dispatch, independent of enum IDs.
# name: byte offset, storage width, low-bit mask; OT name is handled separately.
BOX_HEADER_FIELDS = {
    "TRE3_ATTR_PID": (0, 4, 0xFFFFFFFF),
    "TRE3_ATTR_TID": (4, 4, 0xFFFFFFFF),
    "TRE3_ATTR_FONT_LANG": (0x12, 1, 7),
    "TRE3_ATTR_OT_NAME": (0x14, 7, None),
}


def header_field_profile(r: Rom, getter: int, setter: int, field: int,
                         offset: int, width: int, mask: int | None) -> None:
    for seed in (37, 91, 178):
        cpu, initial = mon_probe(r, field, seed)
        if trace(cpu, getter) is not None or cpu.mon_writes:
            raise NotFound("Box 头部 getter 有额外调用或宝可梦写入")
        if cpu.mon_reads != set(range(offset, offset + width)):
            raise NotFound("Box 头部 getter 读取范围不同")
        expected = initial[offset:offset + width]
        data_writes = {address for address in cpu.writes if DATA <= address < DATA + 0x100}
        if mask is None:
            if (cpu.registers[0] != width
                    or data_writes != set(range(DATA, DATA + width + 1))
                    or bytes(cpu.memory.get(DATA + i, 0) for i in range(width + 1)) != expected + b"\xFF"):
                raise NotFound("OT 名称 getter 的长度/输出/终止符不匹配")
        elif data_writes or cpu.registers[0] != int.from_bytes(expected, "little") & mask:
            raise NotFound("Box 头部 getter 返回值或位掩码不同")

        cpu, initial = mon_probe(r, field, seed)
        # Full-width input, including OT names; initialize before tracking writes.
        cpu.track = False
        sample = bytes((i * 73 + seed + 11) & 255 for i in range(width))
        cpu.write_bytes(DATA, sample)
        cpu.track = True
        if trace(cpu, setter) is not None:
            raise NotFound("Box 头部 setter 有额外调用")
        if (cpu.mon_writes != set(range(offset, offset + width))
                or cpu.data_reads != set(range(width))):
            raise NotFound("Box 头部 setter 访问宽度不同")
        expected_mon = bytearray(initial)
        if mask is None:
            expected_mon[offset:offset + width] = sample
        else:
            original = int.from_bytes(initial[offset:offset + width], "little")
            updated = (original & ~mask) | (int.from_bytes(sample, "little") & mask)
            expected_mon[offset:offset + width] = updated.to_bytes(width, "little")
        actual = bytes(cpu.memory.get(MON + i, initial[i]) for i in range(len(initial)))
        if actual != expected_mon:
            raise NotFound("Box 头部 setter 未保留相邻字节/位域")
        if any(not (MON <= address < MON + 0x100
                    or STACK_TOP - 0x1000 <= address < STACK_TOP + 4)
               for address in cpu.writes):
            raise NotFound("Box 头部 setter 写入额外缓冲区")


def find_box_header_fields(finder, getter: int, setter: int) -> None:
    evidence = {}
    for name, (offset, width, mask) in BOX_HEADER_FIELDS.items():
        def search(name=name, offset=offset, width=width, mask=mask):
            candidates = []
            # Header dispatch only. Encrypted fields need a separate proof.
            for field in range(16):
                try:
                    header_field_profile(finder.rom, getter, setter, field, offset, width, mask)
                    candidates.append(field)
                except NotFound:
                    pass
            evidence[name] = {"candidateIds": candidates, "offset": offset,
                              "width": width, "mask": mask}
            if len(candidates) != 1:
                raise NotFound(f"Box 头部读写行为匹配得到 {len(candidates)} 个编号")
            finder.put(name, candidates[0],
                       "three-input Box header getter/setter; exact widths and preserved surrounding bits")
        finder.try_rule(name, search)
    finder.evidence["boxHeaderFieldCandidates"] = evidence


def find_mon_access(finder) -> None:
    r = finder.rom
    entries = entries_near_constants(r, (0x37, 0x38, 0x40))
    # Full jump tables compare the largest enum instead of each individual field.
    from array import array
    import sys
    halfwords = array("H", r.data)
    if sys.byteorder != "little":
        halfwords.byteswap()
    for index, op in enumerate(halfwords):
        if op & 0xFF00 == 0x2900 and 0x40 <= (op & 255) <= 0x7F:
            position = index * 2
            for entry in range(position, max(-1, position - 0x20), -2):
                if r.u16(entry) & 0xFF00 == 0xB500:
                    entries.add(entry)
                    break
    if len(entries) > MAX_CANDIDATES:
        raise NotFound("跳转表函数候选超过上限")
    incompatible = {}
    for entry in sorted(entries):
        try:
            incompatible[entry] = getter_profile(r, entry, TRE_PARTY_FIELDS)
        except NotFound:
            pass
    finder.evidence["monGetterAbiIncompatible"] = [
        {"address": f"0x{ROM_BASE + entry:08X}", "compatibleWithCheater": False,
         "fields": {f"0x{field:02X}": {"offset": offset, "width": TRE_PARTY_FIELDS[field]}
                    for field, offset in offsets.items()},
         "boxGetter": f"0x{ROM_BASE + box:08X}"}
        for entry, (offsets, box) in incompatible.items()
    ]
    incompatible_setters = {}
    if len(incompatible) == 1:
        getter, (offsets, box_getter) = next(iter(incompatible.items()))
        for entry in sorted(entries - {getter, box_getter}):
            try:
                box_setter = setter_profile(r, entry, offsets, TRE_PARTY_FIELDS)
                if box_setter != box_getter:
                    incompatible_setters[entry] = box_setter
            except NotFound:
                pass
    finder.evidence["monSetterAbiIncompatible"] = [
        {"address": f"0x{ROM_BASE + entry:08X}", "compatibleWithCheater": False,
         "boxSetter": f"0x{ROM_BASE + box:08X}"}
        for entry, box in incompatible_setters.items()
    ]
    if len(incompatible) == 1 and len(incompatible_setters) == 1:
        box_getter = next(iter(incompatible.values()))[1]
        box_setter = next(iter(incompatible_setters.values()))
        find_box_header_fields(finder, box_getter, box_setter)
        # Encrypted Box fields still need independent rules.
        party_ids = {
            "TRE3_ATTR_LEVEL": 0x3C,
        }
        for name, field in party_ids.items():
            finder.put(name, field, "paired TRE party getter/setter width, offset and value probes")
    getters = {}
    rejections = Counter()
    for entry in sorted(entries):
        try:
            getters[entry] = getter_profile(r, entry)
        except NotFound as exc:
            rejections[rejection_kind(str(exc))] += 1
    finder.evidence["monGetterRejections"] = dict(rejections)
    finder.evidence["monEntryScanCount"] = len(entries)
    finder.evidence["monGetterCandidates"] = [f"0x{ROM_BASE + entry:08X}" for entry in getters]
    if len(getters) != 1:
        if incompatible:
            addresses = ", ".join(f"0x{ROM_BASE + entry:08X}" for entry in incompatible)
            raise NotFound(f"发现字段 ABI 不兼容的 getter {addresses}；原始 ATTR 编号不同；原生 ABI 证据已记录，修改器字段映射需独立确认；函数仅保留布局证据")
        raise NotFound(f"当前字段 ABI 的 getter 行为匹配得到 {len(getters)} 个候选；字段编号或未支持的指令需复查")
    getter, (offsets, box_getter) = next(iter(getters.items()))
    finder.put("GetMonData", getter, "ten party fields, two inputs, three-argument Box fallback")
    finder.evidence["monFieldOffsets"] = {f"0x{field:X}": offset for field, offset in offsets.items()}
    finder.evidence["boxGetter"] = f"0x{ROM_BASE + box_getter:08X}"
    def find_setter():
        setters = {}
        rejections = Counter()
        for entry in sorted(entries - {getter, box_getter}):
            try:
                box_setter = setter_profile(r, entry, offsets)
                if box_setter != box_getter:
                    setters[entry] = box_setter
            except NotFound as exc:
                rejections[rejection_kind(str(exc))] += 1
        finder.evidence["monSetterRejections"] = dict(rejections)
        finder.evidence["monSetterCandidates"] = [f"0x{ROM_BASE + entry:08X}" for entry in setters]
        if len(setters) != 1:
            raise NotFound(f"与 getter 十个字段配对的 setter 得到 {len(setters)} 个候选")
        setter, box_setter = next(iter(setters.items()))
        finder.put("SetMonData", setter, "stores match all ten getter fields; three-argument Box fallback")
        finder.evidence["boxSetter"] = f"0x{ROM_BASE + box_setter:08X}"
    finder.try_rule("SetMonData", find_setter)
    # The last field's offset is not sizeof(Pokemon), nor proof of Box ABI.



def copy_helper(r: Rom, entry: int) -> bool:
    # Prove memcpy-like dst/src/byte-count semantics before skipping a helper.
    for size in (8, 12):
        cpu = Probe(r)
        sample = bytes((i * 73 + 37) & 255 for i in range(size))
        cpu.write_bytes(SOURCE, sample)
        cpu.registers[:3] = [DEST, SOURCE, size]
        cpu.track = True
        if trace(cpu, entry) is not None:
            return False
        if {address for address in cpu.writes if DEST <= address < DEST + 0x100} != set(range(DEST, DEST + size)):
            return False
        if any(address < STACK_TOP - 0x1000 and not DEST <= address < DEST + size for address in cpu.writes):
            return False
        if bytes(cpu.read_u8(DEST + i) for i in range(size)) != sample:
            return False
        if bytes(cpu.read_u8(SOURCE + i) for i in range(size)) != sample:
            return False
    return True

def lz_wram_target(r: Rom, target: int) -> bool:
    code = r.data[target:target + 8]
    if code[:4] == b"\x11\xDF\x70\x47":
        return True
    if code[:4] == b"\x12\xDF\x70\x47":
        return False
    # FastLZ77 WRAM wrapper: copy an ARM byte-store routine to the stack,
    # then call it through an ARM function-pointer trampoline.
    cpu = Probe(r)
    cpu.registers[:2] = [SOURCE, DEST]
    call = trace(cpu, target)
    if call is None:
        return False
    buffer, source, size = call.registers[:3]
    if not STACK_TOP - 0x1000 <= buffer < STACK_TOP or not 0x20 <= size <= 0x320:
        return False
    if not copy_helper(r, call.target):
        return False
    source = r.offset(source)
    if source % 4 or not r.valid(source, size) or size % 4:
        return False
    words = [r.u32(source + i) for i in range(0, size, 4)]
    if (not any(word & 0x0C500000 == 0x04400000 for word in words)
            or not any(word & 0x0C500000 == 0x04500000 for word in words)):
        return False
    if buffer + size > STACK_TOP:
        return False
    cpu.write_bytes(buffer, r.data[source:source + size])
    cpu.registers[14] = (ROM_BASE + call.site + 4) | 1
    cpu.registers[15] = ROM_BASE + call.site + 4
    second = trace(cpu, target, resume=True)
    if second is None or second.registers[:3] != (SOURCE, DEST, buffer):
        return False
    trampoline = r.data[second.target:second.target + 64]
    return (b"\x12\xFF\x2F\xE1" in trampoline
            or (b"\x02\xC0\xA0\xE1" in trampoline and b"\x1C\xFF\x2F\xE1" in trampoline))


def dispatcher_profile(r: Rom, entry: int) -> dict[int, CallState]:
    calls = {}
    for mode in (0, 1, 2, 3, 4, 5, 6, 8):
        cpu = Probe(r)
        word = (0x10 | 0x100 << 8) if mode == 0 else mode | 0x100 << 4 | 0x80 << 18
        cpu.write_bytes(SOURCE, word.to_bytes(4, "little") + bytes(4))
        cpu.registers[:2] = [SOURCE, DEST]
        call = trace(cpu, entry, header_copy=True)
        if call is None:
            raise NotFound("解压模式未调用解压器")
        if mode == 0:
            if call.registers[:2] != (SOURCE, DEST):
                raise NotFound("LZ77 分支的 src/dest 参数不匹配")
        else:
            header, data, dest = call.registers[:3]
            if (not STACK_TOP - 0x1000 <= header <= STACK_TOP - 8
                    or data != SOURCE + 8 or dest != DEST):
                raise NotFound("Smol 分支的 header/data/dest 参数不匹配")
            if bytes(cpu.read_u8(header + i) for i in range(8)) != word.to_bytes(4, "little") + bytes(4):
                raise NotFound("Smol 分支没有正确复制八字节头")
        calls[mode] = call
    if len({calls[mode].target for mode in range(1, 7)}) != 1:
        raise NotFound("六个 Smol 模式没有共享解压器")
    if len({calls[0].target, calls[1].target, calls[8].target}) != 3:
        raise NotFound("LZ77/Smol/Tilemap 三个分支未区分")
    if not lz_wram_target(r, calls[0].target):
        raise NotFound("LZ77 分支未确认 WRAM BIOS/ARM 字节写入包装器")
    return calls


def find_decompress(finder) -> None:
    r = finder.rom
    candidates = {}
    rejections = Counter()
    entries = entries_near_constants(r, (6, 7, 8))
    finder.evidence["decompressEntryScanCount"] = len(entries)
    for entry in sorted(entries):
        ops = [r.u16(pos) for pos in range(entry, min(entry + 0xA0, len(r.data) - 1), 2)]
        if not any(op & 0xFFC0 in (0x0700, 0x0F00)
                   or op & 0xF8FF == 0x200F for op in ops):
            continue
        try:
            candidates[entry] = dispatcher_profile(r, entry)
        except NotFound as exc:
            rejections[rejection_kind(str(exc))] += 1
    finder.evidence["decompressRejections"] = dict(rejections)
    finder.evidence["wramDecompressCandidates"] = [f"0x{ROM_BASE + entry:08X}" for entry in candidates]
    if len(candidates) != 1:
        raise NotFound(f"八个压缩模式和 WRAM 分支行为匹配得到 {len(candidates)} 个候选")
    entry, calls = next(iter(candidates.items()))
    finder.put("DecompressDataWithHeaderWram", entry,
               "modes 0/1..6/8, copied header, argument flow and WRAM LZ target")
    finder.evidence["decompressBranches"] = {
        label: f"0x{ROM_BASE + calls[mode].target:08X}"
        for label, mode in (("lz77", 0), ("smol", 1), ("tilemap", 8))
    }
