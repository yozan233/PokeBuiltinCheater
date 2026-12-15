---
name: gba-pokemon-builtin-cheater
description: 维护 PokeBuiltinCheater 的 GBA 宝可梦内置修改器，查找重编译 ROM 的数据和函数地址，适配符号与数据布局，实现菜单入口、道具入口与穿墙 hook，维护火箭队版本的数据处理和中英文资源。适用于本项目源码、地址定位与 ROM 注入流程。
---

# GBA 宝可梦内置修改器

## 使用边界与资料

先遵守仓库根目录的 [AGENTS.md](../../../AGENTS.md)。默认进行静态分析和修改；构建、文本生成、测试、模拟器、finder 和技能验证脚本均需用户明确要求后执行。文中的命令用于相应操作已获明确授权的任务。

以当前源码和用户提供的具体 ROM 修订为准，历史记录用于辅助定位。主要资料：

- [README.md](../../../README.md)：目标、输入文件名、使用方式与兼容限制。
- [build.py](../../../build.py)：构建参数、游戏入口与穿墙 hook 的校验和写入流程。
- [rom_offsets.json](../../../rom_offsets.json)：逐目标符号与布局。
- [build_sources.ini](../../../build_sources.ini)：源码和链接顺序。
- [finder/README.md](../../../finder/README.md)：本项目地址查找工具的命令、规则选择和报告格式。
- [src/header/](../../../src/header/)：原生接口、结构和火箭队版本的专用适配。

查找重编译 ROM 的数据、函数、RAM 变量、表边界或属性编号时，读取 [重编译 ROM 地址定位](references/rom-address-lookup.md)，按旧布局、火箭队版本 3.x 和跨修订迁移选择路线。

## 当前构建约定

- `build.py` 每次显式接收一个目标，接受大小写输入。目标集合同时涉及 `build.py` 的 `BUILD_TARGETS`、`build_text.py` 的 `SUPPORTED_VERSIONS` 及文本资源别名。
- 当前目标为 `CHUAN_SHUO_1585`、`CHUAN_SHUO_1668`、`TRE_210`、`TRE_301`、`TRE_304`～`TRE_309`、`TRE_310`、`TRE_310_REV1`。新增或移除目标时按当前源码更新相关清单。
- 默认替换菜单【退出】入口，`--item` 选择道具入口，每次使用其中一种模式。两个 `CHUAN_SHUO` 目标使用 `--item`。
- 道具设置集中在 `build.py` 顶部：`ITEM_ID = None` 使用目标的 `NEW_GAME_ITEM`，`ITEM_AS_KEY_ITEM = False`。继续通过这些常量配置道具，入口模式使用现有 `--item` 参数。
- `ENGLISH_RESOURCE = True` 默认生成英文资源并定义同名编译宏；`False` 生成中文资源及对应布局。资源语言和 C 编译宏必须一致。
- 输入取自目标的 `input_rom`，输出为 `<小写目标>_cheater.gba` 及同名 `.map`，原始 ROM 保留。不同入口和语言会覆盖同一目标的上一份输出。
- Windows 使用 `tools/devkitARM/bin/` 和 `tools/armips/armips.exe`，Python 仍单独提供；其他系统从 PATH 查找工具。`tools/` 由工具链子模块提供，具体要求以主项目 README 和当前构建入口为准。

用户明确要求构建时的例子：`python build.py tre_310_rev1`，或 `python build.py chuan_shuo_1668 --item`。`clean` 会删除 `build/` 和所有已配置目标的 ROM/map 输出，执行前需用户明确要求这一清理范围。

## 定位问题与适配新目标

1. 从现有配置与工作区确认输入文件、修订、目标、菜单或道具入口、资源语言和用户观察，再补充确认缺失信息。
2. 从相关调用追到原生函数、符号槽、结构字段及 ROM 注入点，按实际 ROM 确认地址和 ABI。
3. 新目标除地址表外，还需核对目标集合、文本别名、结构/字段映射、编译宏、入口和 README。修改范围聚焦于任务要求的目标。
4. 保持对输入指针、指令、表边界和空闲区域的检查完整。遇到差异时，追踪原生代码和数据，查明原因后完成该目标的适配。
5. 静态审阅时追踪全部受影响消费者，包括 C、汇编、生成器和配置；只根据已有证据说明结论。需要反汇编、构建或游戏内验证时，遵守用户对执行的授权范围。

`TRE_310` 和 `TRE_310_REV1` 分别维护独立配置，按各自 ROM 核对菜单、Diploma 背景和性格表地址。

## 地址、链接与空闲区

- GBA ROM 基址为 `0x08000000`，文件偏移为 ROM 地址减去基址；本构建器支持最大 32 MiB 输入。计算前明确数值属于 ROM 地址、文件偏移、RAM 地址还是标量。
- `rom_offsets.json` 以目标名直接作为顶层键。`symbols` 的 `address` 为十六进制字符串，`thumb: true` 由生成器在链接值上加 `|1`。
- 区分原生函数地址、直接数据地址、存放指针的槽和链接标量。例如 `gItemsPtr[0]` 是道具表，`gTasks` 是映射地址上的数组；`MON_DATA_SIZE`、表数量和 `TRE3_ATTR_*` 的符号数值直接用于尺寸、数量或字段编号计算。
- `prepare()` 生成 `build/rom_offsets.ld`，`render()` 生成 `build/insert.asm`；文本生成到 `build/resource_text.c`。维护对应源配置或生成器，由生成流程更新产物。
- `build_sources.ini` 的 `[sources]` 条目顺序就是链接顺序，每个源文件 stem 保持唯一。新增源码纳入清单，并保留既有对象顺序；当前链接还使用 `-z muldefs`。
- 先在 `INSERT_ADDRESS` 链接估算大小，再扫描输入 ROM 中连续 `0xFF` 区域，保留前置填充并四字节对齐；按选定地址重新链接并检查最终空间，基于实际输入 ROM 生成副本。
- 输出先生成到 `build/` 再替换根目录产物，原始输入 ROM 始终保留。空间不足时停止并报告，保留游戏原有数据。

## 数据和函数地址查找

- 先确定待查符号的类型和本项目调用方式，再选择特征字节、指针引用、原生调用链、结构识别或跨版本比对。具体锚点、定位步骤和报告读法见 [地址定位参考](references/rom-address-lookup.md)。
- 传绿等旧布局可从 Diploma、特殊函数表和脚本命令表追踪；火箭队版本 3.x 使用独立的结构与函数规则，按原生调用和表结构确认位置。
- 同一修订优先查其原生 literal、回调槽和真实表项；相近版本地址用于缩小搜索范围，具体迁移量逐项确认。文件名、游戏代码和哈希用于描述样本，定位依据来自结构和语义。
- 区分原始匹配、静态候选、静态已核对和运行实测；每项说明命中位置、指针槽/目标地址、调用或字段依据、歧义和待补证据。候选经逐项审阅后用于配置适配。
- 使用自动查找工具前确认其输入、报告位置、符号模板及配置写入范围，并遵守当前任务的执行授权。生成候选报告与导入正式映射分开处理。
- 用户要求落实适配时，只回填本项目需要且已审阅的符号，同时核对本项目的 Thumb、标量和 ABI 约定。外部参考提供线索，具体实现以当前项目为准。

### finder 使用方法

在用户已授权执行查找脚本时，从仓库根目录调用本项目的 `finder/find_offsets.py`。已配置目标示例：

```shell
python finder/find_offsets.py "PkmnTeamRocket-3.1-rev1.gba" --version TRE_310_REV1
python finder/find_offsets.py "传说绿宝石1.6.6.8.9.1.gba" --version CHUAN_SHUO_1668
```

预期为火箭队版本 3.x、尚未配置的新样本可借用现有符号模板：

```shell
python finder/find_offsets.py "new-game.gba" --version NEW_REBUILD --schema-version TRE_310_REV1 --layout tre3 --output finder/result/new-game_offsets.json
```

- 默认配置是仓库根目录的 `rom_offsets.json`，默认报告写到 `finder/result/`，`--output` 使用 `.json` 文件名。输入路径和显式输出路径相对于当前工作目录；同一路径的报告会被覆盖。
- `--version` 设置报告标签，ROM 修订通过样本证据确认，新增配置作为单独的适配步骤处理。`--schema-version` 选择符号清单，借用模板时仅取元数据；`--config` 可指定另一份只读配置。
- `--layout auto` 根据结构选择路线；`legacy` 使用旧布局规则，`tre3` 要求通过 3.x 结构检查。`TRE_210` 按旧布局使用 `legacy` 路线。
- 模板默认优先使用报告标签对应的配置，否则选择配置顺序中第一个匹配布局的模板；需要固定清单时显式填写 `--schema-version`。完整参数和默认文件名见 [finder 使用说明](../../../finder/README.md)。
- 先看 `layout`、`schemaVersion`、`schemaUsedAsTemplate` 和 `layoutProbeFailure`，确认规则与清单；再审阅 `symbols` 的 `status`、`source`、`reason` 及 `layoutEvidence`。3.x 报告的 `lookupState`/`ruleCoverage` 用于区分未实现、依赖缺失和规则失败。
- 未定位项按 [地址定位参考](references/rom-address-lookup.md) 继续追踪。工具负责生成报告，正式映射经审阅后按用户要求单独写入 `rom_offsets.json`。ABI 有差异的匹配先作为布局证据，完成调用适配后再用于接口映射。

## 游戏入口与穿墙 hook

分别核对代码写入与游戏入口接入，追踪 payload、入口、原生回调、退出/淡出流程和穿墙跳板。

### 菜单入口

- 读 `read_menu_hook()`、`render()` 和 `src/exit_asm.s`。检查 `gText_MenuExitPtr`、`StartMenuExitCallbackPtr` 以及原生 `StartMenuExitCallback`。
- 当前构建器兼容旧映射的文件偏移和火箭队版本的 GBA 地址；按字段类型和现有转换规则换算。
- 检查原始退出回调，再替换原 ROM 中匹配的四字节对齐回调引用，覆盖菜单动作及淡出比较路径；菜单文字也需写入。原生回调本身保留供 `exit_asm` 调用。
- 菜单映射为零时使用 `--item`；用户要求适配菜单时，从目标 ROM 的原生引用查明地址。

### 道具入口

- 读 `read_item_hook()`、`render()`、`src/item_use_cheater.c` 和 `src/sys_function.c`，分别核对道具记录尺寸和字段位置。
- 旧布局读取条目 `+0x0E` 的 ID，场外类型位于 `+0x1B`、回调位于 `+0x1C`；火箭队版本 3.x 的 ID 位于 `+4`、回调位于 `+8`，类型和口袋分别位于 `+0x20`、`+0x1E` 的位域。写入这些位域时需保留无关位。
- 火箭队版本 3.x 检查 `ITEM_TABLE_COUNT`，各布局均核对指定条目 ID、表地址、边界、函数 ABI 和运行流程。
- 火箭队版本 3.x 通过原生返回地图流程设置 `CheaterScript` 并释放道具任务；旧改版使用 `main_func` 回调。分别维护对应生命周期，包装函数明确调用原生入口。
- 道具使用后保留原数量，战斗效果和新游戏 PC 初始道具保持原设置。已有存档需持有该道具；更改口袋后，通过重新取得道具更新存档中的口袋归属。

### 穿墙 hook

- 同时阅读 `read_through_wall_hook()`、`render()` 和 `src/Chuan.asm`。匹配被覆盖的 Thumb BL、碰撞目标、周边指令、寄存器含义及返回点。
- 火箭队版本 3.x 当前在 `PlayerNotOnBikeMoving + 0x10` 覆盖八字节，包含 BL、CMP、BNE；跳板保留允许行走与受阻两条返回路径。`TRE_210` 和传说绿宝石分别按各自旧布局分支维护覆盖序列和返回点。
- `throughWallFlag` 借用原生字符串缓冲区字节，其地址和生命周期都需要按目标核对。

## 火箭队版本的数据与运行时适配

按任务读取 `src/header/tre_3x.h`、`tre_3x_mon_fields.h`、`tre_3x_runtime.h`，以及 `src/func_proxy.c`、`src/sys_function.c`、`src/change_pid_2.c`。

- 已适配火箭队版本 3.x 的种族、招式和道具记录尺寸分别为 `0xA8`、`0x3C`、`0x2C`，名称可能通过记录内指针读取。适配其他目标时独立核对其布局。
- 种族/招式/道具表数量来自目标标量，包含零号、保留和未命名槽。结合有效范围、结束符、保留槽和相邻数据共同确认表尾。
- UI 仍使用旧 `ATTR_*`，由 `Tre3MonField()` 映射到该版本的原生字段 ID。未映射字段保留无效哨兵，每个有效映射均提供目标 ROM 中的依据。
- `data.h` 将应用层调用转到火箭队版本的包装函数，`func_proxy.c` 直接调用原生符号。核对声明、参数、返回值及宏包含关系，确保包装层调用落到原生入口并符合目标 ABI。例如火箭队版本 3.x 的分配器多一个参数，随机数包装取高 16 位。
- 原生昵称缓冲区可达 13 字节，当前 UI 编辑十字节，读写包装负责截断和补结束符。分别维护表名称长度与昵称编辑容量，调用原生接口时使用足够的缓冲区。
- 运行态保存于堆内存，修改器 task 的 `priv[12..15]` 专用于保存标记和指针；进入、失败清理和退出需配套，临时状态沿用独立的堆存储。
- 链接脚本将本项目 data/bss 纳入 ROM；运行状态沿用堆分配与任务持有方式。
- 宝可梦数据尺寸按目标选择：传绿 1.5.8.5 为 `0x54`，传绿 1.6.6.8.9.1 为 `0x50`，火箭队版本当前为 `0x64`。队伍步长、分配、复制和校验统一使用对应目标的尺寸。
- 火箭队版本 3.x 的复制/PID 修改保留整份扩展数据，配套处理加密、子结构顺序与校验和；`pokemonDataNotEncrypted` 的目标维护独立的数据处理路径。
- 按 README 记录病毒字段、捕获地点和背包容量的现有兼容范围，并围绕用户要求安排修复和验证。

## 文本、语言与图像资源

- 文本源在 `src/resource_text.json`，编码在 `charmap.txt`，`build_text.py` 负责生成；新增目标检查别名和版本文字，新增资源同时检查资源顺序、声明、表和调用者。
- `$` 对应结束符，控制符也经 charmap 编码，`encode_text`/`encode_resource` 负责游戏字符转换。
- 作者/版本文字的历史 CRC、`^ 0xAB` 保护已去除；`DecryptBoxMon`、`EncryptBoxMon` 和宝可梦校验逻辑继续用于游戏数据处理。处理加密相关任务时，先明确其属于文本保护、字符编码还是游戏数据。
- 保留中英文资源及 `ENGLISH_RESOURCE` 控制的布局/键盘。中文姓名输入保留中文选字、首字母翻页及英文字符、数字；游戏名称按输入 ROM 的原文显示。
- 文本变长时沿调用链检查窗口宽度、光标、缓冲区和终止符。图像异常时沿种族/道具记录、图像与调色板指针及加载接口排查。

## 完成说明

交付时指出变更涉及的目标、入口、语言、已完成的审阅或验证，以及待验证行为。静态审阅说明映射与引用依据；构建和游戏实测结论分别对应实际执行记录，脚本执行遵守用户明确授权的范围。

用户要求运行验证时，按变更选择项目：菜单或道具进入/退出、返回地图、昵称/属性/PID 修改与复制、保存后重载、列表/图像显示、穿墙开关和碰撞恢复。使用存档副本，按实际目标、修订和操作范围报告结果。
