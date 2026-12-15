# ROM 地址查找

`find_offsets.py` 读取 GBA ROM，为项目 `rom_offsets.json` 中的符号生成候选地址报告。只依赖 Python 3.9 或更高版本的标准库，不需要 ARM 工具链。

查找器不修改 ROM 或配置，不参与 `build.py` 构建流程。报告中的候选需要逐项审阅，不能作为已通过游戏验证的映射。本工具移植自 PokeEM_Cheater_Rebuild 的地址查找实现。

## 使用方法

以下命令从项目根目录运行。输入路径和显式报告路径相对于当前工作目录，默认配置始终取本项目根目录的 `rom_offsets.json`。

查找已配置目标：

```shell
python finder/find_offsets.py "PkmnTeamRocket-3.1-rev1.gba" --version TRE_310_REV1
python finder/find_offsets.py "传说绿宝石1.6.6.8.9.1.gba" --version CHUAN_SHUO_1668
```

也可不指定报告标签，让工具根据结构选择规则：

```shell
python finder/find_offsets.py "game.gba"
```

分析尚未配置、预期使用火箭队版本 3.x 布局的新样本时，显式指定符号模板和报告位置：

```shell
python finder/find_offsets.py "new-game.gba" --version NEW_REBUILD --schema-version TRE_310_REV1 --layout tre3 --output finder/result/new-game_offsets.json
```

`NEW_REBUILD` 是报告标签，不会在配置中创建目标。模板只提供符号清单和元数据，不会把模板地址当作新样本的参考值。

| 参数 | 用途 |
| --- | --- |
| `rom` | 必填，待分析的 GBA ROM 路径 |
| `--version` | 报告标签，大小写不敏感，使用字母、数字和下划线；与现有目标同名时默认使用其符号配置 |
| `--schema-version` | 显式选择 `rom_offsets.json` 中的符号模板，不证明输入 ROM 属于该版本 |
| `--layout auto` | 默认值；检查结构后选择 `tre3` 或 `legacy` |
| `--layout legacy` | 使用传绿等旧布局的特征和调用链规则 |
| `--layout tre3` | 使用火箭队版本 3.x 规则，结构不符时报错 |
| `--config` | 选择另一份符号配置，仅用于读取 |
| `--output` | 指定以 `.json` 结尾的报告路径；默认写入 `finder/result/` |

## 规则和模板选择

- `auto` 通过 ROM 结构选择规则，哈希只标记已知样本。未指定 `--version` 时，已知样本使用识别标签，其余使用 `TRE_3X_UNKNOWN` 或 `LEGACY_UNKNOWN`。
- 已配置目标是否要求 3.x 布局由其 `TRE_3X` 宏决定。`TRE_210` 使用旧布局，不因 `TRE_` 前缀而强制进入 3.x 规则。
- 显式 `--schema-version` 优先；否则使用报告标签对应的配置，没有对应配置时按 JSON 中的顺序选取第一个匹配布局的符号模板。需要固定查找清单时显式指定模板。
- 符号模板必须匹配选中的布局。已指定 3.x 配置或强制 `tre3` 时，结构检查失败会停止，不回退到旧规则。
- 未指定版本且 `auto` 的结构检查失败时会尝试旧规则，失败原因保留在 `layoutProbeFailure`。这不证明 ROM 一定属于旧布局；已知预期为 3.x 的样本可用 `--layout tre3` 检查。

火箭队版本 3.x 规则检查 32 MiB 的 BPEE ROM、GFRomHeader、种族/道具/招式记录和图标调色板等结构。平衡数据变化不要求新增哈希，但表结构或名称语言变化可能使规则失败，需要人工分析。

## 报告位置与内容

默认文件名为 `<报告标签>_<ROM文件名主体>_offsets.json`。使用默认未知标签时，标签后附加 SHA-256 的前八位，区分同名样本。显式 `--output` 按给定路径写入；再次使用同一路径会覆盖原报告。

例如，第一个使用示例的默认输出为：

`finder/result/TRE_310_REV1_PkmnTeamRocket-3.1-rev1_offsets.json`

`finder/result/` 已加入 Git 忽略规则，不随源码提交。报告使用 `.json` 文件名，并保留输入 ROM、本项目默认配置和本次选用的符号配置。

| 字段 | 含义 |
| --- | --- |
| `rom`、`sha256`、`detectedVersion` | 输入样本、哈希及已知样本标签 |
| `version` | 本次报告标签 |
| `schemaVersion`、`schemaUsedAsTemplate` | 使用的配置及是否仅借用其符号元数据 |
| `layout`、`layoutProbeFailure` | 实际规则路线及自动结构检查失败原因 |
| `layoutEvidence` | 表结构、函数 ABI 和字段分析等证据；其中的诊断地址不一定满足候选条件 |
| `message`、`summary` | 状态统计 |
| `symbols` | 逐符号的状态、候选值、来源或未完成原因 |

逐符号状态：

- `候选`：规则找到的待审阅结果，`source` 说明依据。
- `冲突`：不同规则得到不同值。
- `未定位`：依赖缺失、规则失败或没有对应实现，查看 `reason`。
- `需人工处理`：需要人工核对；`参考值` 仅来自所选的同名配置，不是本次查找到的值。借用其他版本模板时不提供其地址作为参考值。
- `暂不支持`：保留的状态类别，不表示已经完成搜索。

火箭队版本 3.x 报告还提供 `lookupState` 和 `ruleCoverage`，区分 `candidate`、`conflict`、`not_implemented`、`dependency_missing` 和 `rule_failed`。未实现规则不等于扫描后确认不存在。

## 能力与边界

旧布局使用特征字节、ROM 指针、Thumb BL、literal、回调和已知表项追踪。3.x 规则独立检查表结构、菜单索引读取、性格表、部分道具语义及 getter/setter 和解压函数的行为。

并非所有符号都有自动规则。尤其种族/招式表数量、完整 Box 字段和加密语义、部分函数及 RAM 地址仍需人工核对。`schema.py` 将数量和属性编号标为标量，只负责分类，不代表已经实现对应查找。

`thumb.py` 只解码查找需要的指令，`emulator.py` 在私有内存中进行有界 Thumb 分析，不运行完整游戏。指令未支持、ARM 切换、无效访存或超限都会使相关规则停止，报告中的零候选不能直接解释为函数不存在。

ROM 地址、RAM 地址、指针槽和标量需要分别理解；Thumb 函数候选保存偶数入口，配置的 `thumb: true` 在链接时设置最低位。匹配函数地址还需核对参数、返回值、字段编号和副作用，不能只看函数名称或前几条指令。

审阅报告后，按需人工更新 `rom_offsets.json`。本目录不提供自动导入器。构建和游戏内验证需要分别进行，候选报告不代表注入与运行成功。

## 文件职责

| 文件 | 职责 |
| --- | --- |
| `find_offsets.py` | 命令入口、旧布局规则、模板选择及报告输出 |
| `tre3.py` | 火箭队版本 3.x 的结构、菜单、性格表和道具规则 |
| `tre3_functions.py` | 函数、字段及解压分派的有界语义分析 |
| `thumb.py` | ROM 读取、特征查找、指针与部分 Thumb 指令解码 |
| `emulator.py` | 私有内存和受限 Thumb 指令分析 |
| `schema.py` | 数量、字段编号等标量定义与范围 |
