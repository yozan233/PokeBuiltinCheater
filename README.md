# PokeBuiltinCheater

面向第三世代 GBA 宝可梦重编译 ROM 的内置修改器。将修改器编译并注入指定 ROM，生成可在游戏内打开修改器的 GBA 副本。

- 支持宝可梦属性、性格、特性、招式、个体值、努力值及姓名编辑。
- 提供背包道具修改、图鉴升级、穿墙等辅助功能，实际可用功能取决于目标 ROM。
- 支持中英文界面、对应的文字布局和姓名键盘，默认英文。
- 自动寻找 ROM 中的空闲区域，支持菜单入口和道具入口。

![修改器界面（中文示例）](screenshot.png)

## 构建环境

- Python 3.9 或更高版本。
- Windows：使用 `tools/` 子模块提供的工具链，无需安装 GNU Make 或 MSYS2，也无需修改系统 `PATH`。
- 其他系统：在 `PATH` 中提供 `arm-none-eabi-gcc`、`arm-none-eabi-as`、`arm-none-eabi-ld` 和 `armips`。

Windows 工具目录应包含 `tools/devkitARM/` 和 `tools/armips/armips.exe`。若 armips 提示缺少 `msvcp140.dll` 或 `vcruntime140.dll`，需安装 Microsoft Visual C++ x64 运行库。

## 快速开始

克隆项目及工具链子模块：

```shell
git clone --recurse-submodules https://github.com/yozan233/PokeBuiltinCheater.git
cd PokeBuiltinCheater
```

已有工作区可执行 `git submodule update --init`。工具链使用同一 GitHub 账号下的相对仓库地址，克隆时需能访问该仓库。

将对应的原始 ROM 放入项目根目录，文件名见下方版本表。例如，将 `PkmnTeamRocket-3.1-rev1.gba` 放入根目录后执行：

```shell
python build.py tre_310_rev1
```

成功后生成 `tre_310_rev1_cheater.gba` 和 `tre_310_rev1_cheater.map`。

每次构建必须指定一个目标，目标名不区分大小写。不带目标参数时显示用法并报错。

## 支持的 ROM 版本

| 构建目标 | 输入 ROM 文件名 | 可用入口 |
| --- | --- | --- |
| `CHUAN_SHUO_1585` | `传说绿宝石1.5.8.5.gba` | 道具 |
| `TRE_210` | `西班牙火箭队一至五周目汉化版 汉化by兔砸博士.gba` | 菜单 / 道具 |
| `CHUAN_SHUO_1668` | `传说绿宝石1.6.6.8.9.1.gba` | 道具 |
| `TRE_301` | `PkmnTeamRocket-3.0.1.gba` | 菜单 / 道具 |
| `TRE_304` | `PkmnTeamRocket-3.0.4.gba` | 菜单 / 道具 |
| `TRE_305` | `PkmnTeamRocket-3.0.5.gba` | 菜单 / 道具 |
| `TRE_306` | `PkmnTeamRocket-3.0.6.gba` | 菜单 / 道具 |
| `TRE_307` | `PkmnTeamRocket-3.0.7.gba` | 菜单 / 道具 |
| `TRE_308` | `PkmnTeamRocket-3.0.8.gba` | 菜单 / 道具 |
| `TRE_309` | `PkmnTeamRocket-3.0.9.gba` | 菜单 / 道具 |
| `TRE_310` | `PkmnTeamRocket-3.1.gba` | 菜单 / 道具 |
| `TRE_310_REV1` | `PkmnTeamRocket-3.1-rev1.gba` | 菜单 / 道具 |

输入文件名由 [rom_offsets.json](rom_offsets.json) 的 `input_rom` 字段指定。表中列出已配置的适配目标，不代表每个版本的全部功能、入口和语言均经过实测。

`TRE_310` 与 `TRE_310_REV1` 使用独立配置。rev1 按提供的 ROM 文件名区分，其菜单、Diploma 背景和性格表地址与原 3.1 不同。相同版本号的 ROM 也可能存在数据布局差异，不能仅通过重命名文件套用配置。

## 语言选择

修改 [build.py](build.py) 顶部配置：

```python
ENGLISH_RESOURCE = True
```

| 配置值 | 界面与输入 |
| --- | --- |
| `True`（默认） | 定义 `ENGLISH_RESOURCE` 编译宏，使用英文文本、布局及英文字母和数字键盘 |
| `False` | 不定义该宏，使用中文文本、布局，保留中文选字、首字母翻页及英文输入 |

构建脚本同步选择文本资源和编译宏。宝可梦、招式、道具等游戏名称仍从输入 ROM 读取，界面语言设置不会翻译这些名称。

两种语言使用相同的构建命令和输出文件名，切换语言后重新构建会覆盖上次输出。

## 游戏内入口

### 菜单入口

不加 `--item` 时，将游戏菜单的【退出】项替换为【CHEAT】或【作弊】：

```shell
python build.py tre_310
python build.py tre_310_rev1
python build.py tre_210
```

### 道具入口

加上 `--item`，通过指定道具的场外使用效果打开修改器：

```shell
python build.py tre_310_rev1 --item
python build.py chuan_shuo_1585 --item
python build.py chuan_shuo_1668 --item
```

`CHUAN_SHUO_1585` 和 `CHUAN_SHUO_1668` 尚无菜单映射，必须使用 `--item`。

道具配置同样位于 `build.py` 顶部：

| 配置 | 默认值 | 含义 |
| --- | --- | --- |
| `ITEM_ID` | `None` | 使用目标配置的 `NEW_GAME_ITEM`；填写编号可指定被替换的道具 |
| `ITEM_AS_KEY_ITEM` | `False` | 改为 `True` 时，将该道具放入重要道具口袋 |

使用该道具会关闭背包、返回地图并打开修改器，道具不会消耗。已有存档需自行持有对应道具；修改口袋类型后，应重新取得该道具。战斗效果和新游戏 PC 初始道具保持原有设置。

## 输出与清理

输出位于项目根目录，名称为小写目标名加 `_cheater.gba`，同时生成同名 `.map` 链接映射文件。菜单入口、道具入口和两种语言共用输出名，再次构建会覆盖同一目标的旧输出。

构建根据实际链接大小寻找连续填充 `0xFF`、四字节对齐的空闲区，并按最终地址重新链接和检查空间。没有足够空间时停止并报错；终端会显示选中的 ROM 地址和文件偏移。`INSERT_ADDRESS` 仅用于首次链接估算尺寸。

中间文件保存在 `build/`，包括文本资源、`rom_offsets.ld` 和 `insert.asm`。构建完成后输出修改后的 ROM 副本，原始输入 ROM 不会被改写。

```shell
python build.py clean
```

此命令删除 `build/`，以及**所有已配置目标**在根目录下的 `_cheater.gba` 和 `.map` 输出；保留输入 ROM、存档和其他文件。

## ROM 地址查找

项目提供独立的 [finder](finder/README.md)，用于读取目标 ROM，查找数据和函数地址并生成候选报告：

```shell
python finder/find_offsets.py "PkmnTeamRocket-3.1-rev1.gba" --version TRE_310_REV1
```

只需 Python 标准库，默认读取本项目的 `rom_offsets.json`，报告写入 `finder/result/`。查找过程不修改 ROM 或配置；候选需要人工核对后再用于适配，不代表构建或游戏验证通过。目标标签、符号模板和规则选择见 [finder 使用说明](finder/README.md)。

## 源码与配置

| 路径 | 用途 |
| --- | --- |
| [src/](src/) | 修改器逻辑、界面、输入及资源 |
| [src/header/tre_3x.h](src/header/tre_3x.h) | TRE 3.x 表结构适配，相关头文件提供字段与运行时适配 |
| [src/resource_text.json](src/resource_text.json) | `zh`、`en` 文本及目标别名 |
| [src/resource.c](src/resource.c) | 资源表、作者文字及数据尺寸、名称长度配置 |
| [charmap.txt](charmap.txt) | 字符编码和控制符；文本中的 `$` 表示结束符 |
| [rom_offsets.json](rom_offsets.json) | 输入文件名、ROM 符号地址、Thumb 属性、编译宏和布局标量 |
| [build.py](build.py) | 构建入口、ROM 检查、空闲区选择及钩子注入 |
| [build_text.py](build_text.py) | 文本资源生成，支持 `--language en/zh`，默认 `en` |
| [build_sources.ini](build_sources.ini) | 源码清单，条目顺序也是链接顺序 |
| [finder/](finder/) | ROM 数据、函数与布局的候选查找和报告工具 |
| [src/linker.lsc](src/linker.lsc) | 链接配置，接收自动选择的注入地址 |
| [tools/](tools/) | 独立的 Windows 构建工具链子模块 |

`build_sources.ini` 统一使用 `[sources]`，条目写成 `名称 = 路径`，支持 `;` 和 `#` 注释。源码文件名不能重复；`build/resource_text.c` 是构建时生成并参与链接的文本资源。

## 兼容性说明

适配新 ROM 时需要核对原生函数、指针槽、数据结构和钩子位置。菜单模式检查原生退出回调，道具模式读取原生道具表，穿墙钩子检查被覆盖的指令；这些检查用于发现部分布局差异，不能替代游戏内验证。

- 宝可梦数据尺寸分别为 `CHUAN_SHUO_1585` 的 `0x54`、`CHUAN_SHUO_1668` 的 `0x50`、TRE 3.x 的 `0x64`；`TRE_210` 沿用 `0x64` 配置。
- TRE 3.x 使用种族 `0xA8`、招式 `0x3C` 的记录尺寸，种族、招式、道具名称长度分别为 13、29、20；其他版本保留各自布局。
- TRE 病毒字段仍有兼容限制；捕获地点界面和背包容量保留 8 位处理。
- 穿墙标志借用原生字符串缓冲区中的字节，仍需结合目标 ROM 验证。

建议使用存档副本检查菜单或道具进入与退出、属性和道具修改、姓名输入、图像显示及穿墙功能。

## 分发范围

仓库发布源码及构建配置，游戏 ROM、存档和构建产物由使用者自行准备或生成。发布文件应从 Git 跟踪内容整理，避免将本地 ROM、存档、缓存和开发工具运行文件一起打包。

