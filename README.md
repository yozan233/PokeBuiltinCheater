# PokeBuiltinCheater

面向第三世代 GBA 宝可梦 ROM 的内置修改器。

支持绿宝石、火红、红宝石三个构建目标。修改器包含精灵属性、招式、背包道具、姓名输入及其它辅助功能；实际可用功能与游戏版本及 ROM 改动有关。

![修改器界面](screenshot.png)

## 构建环境

- Python 3.9 或更高版本。
- Windows：使用项目内的 `tools/`，无需安装 GNU Make 或 MSYS2，也无需修改系统 `PATH`。工具目录应包含：
  - `tools/devkitARM/`（完整工具链）
  - `tools/armips/armips.exe`
- Windows 的 armips 需要 Microsoft Visual C++ 运行库（msvcp140.dll、vcruntime140.dll）。
- 其他系统：在 `PATH` 中提供 `arm-none-eabi-gcc`、`arm-none-eabi-as`、`arm-none-eabi-ld` 和 `armips`。
- 通过 `python build.py` 构建。脚本会先生成编译所需的文本资源和地址配置。

Windows 工具链作为 `gba-build-toolchain` 子模块挂载在 `tools/`。克隆时使用 `git clone --recurse-submodules`，已有工作区可执行 `git submodule update --init`。子模块使用同一 GitHub 账号下的相对地址；克隆时需要有工具仓库的读取权限。

在项目根目录放入对应的原始 ROM，再执行构建命令。文件名使用小写：`bpee0.gba`、`bpre0.gba`、`axve0.gba`。构建单个目标只需提供对应的 ROM；构建全部目标需准备这三个文件。

## 构建命令

```shell
# 全部三个中文目标
python build.py all

# 绿宝石（默认目标）
python build.py
python build.py bpee0

# 火红
python build.py bpre0

# 红宝石
python build.py axve0
```

默认修改开始菜单的【退出】项。增加 `--item` 可切换为修改道具的场外使用效果：

```shell
# 绿宝石：使用指定道具打开修改器
python build.py bpee0 --item

# 全部三个目标使用道具模式
python build.py all --item
```

道具设置直接修改 build.py 顶部常量：

- `ITEM_ID = 13`：被替换的道具编号，默认为伤药，使用目标 ROM 的编号。
- `ITEM_AS_KEY_ITEM = False`：是否改放重要道具口袋；True 时火红使用口袋 2，绿宝石、红宝石使用口袋 5。

道具模式下，选定的道具会被设为可在场外使用。使用该道具后，通过原游戏函数关闭背包并返回地图，再执行包含淡出的修改器脚本，销毁道具任务并打开修改器。该模式保留原【退出】菜单项，不消耗所用道具，不修改战斗中的道具效果，也不改写新游戏 PC 初始道具；已有存档需自行持有该道具。从普通口袋改为重要道具时，应在游戏中重新取得道具，以放入正确口袋。

输入和输出文件均位于项目根目录：

| 目标 | 输入 ROM | GBA 副本 | 链接映射文件 |
| --- | --- | --- | --- |
| BPEE0（绿宝石） | `bpee0.gba` | `bpee0_cheater.gba` | `bpee0_cheater.map` |
| BPRE0（火红） | `bpre0.gba` | `bpre0_cheater.gba` | `bpre0_cheater.map` |
| AXVE0（红宝石） | `axve0.gba` | `axve0_cheater.gba` | `axve0_cheater.map` |

构建时会复制输入 ROM，在副本的 `0x08F20000` 地址（文件偏移 `0x00F20000`）写入修改器代码，不修改输入 ROM。可在 `build.py` 中调整 `INSERT_ADDRESS`；调整前需确认目标 ROM 在该位置有足够的空闲空间。

默认菜单模式会将开始菜单原有的【退出】项替换为【作弊】，点击后通过 exit_asm 关闭原菜单并打开修改器，同时更新菜单淡出判断中的回调指针。按 B 或 START 关闭开始菜单的原有操作不变。两种模式使用相同的输出文件名，后一次构建会覆盖该目标的前一次输出。

rom_offsets.json 中的 menu_hook 配置菜单项相对 sStartMenuItems 的偏移，以及淡出判断指针相对 HandleStartMenuInput 的偏移。菜单模式会先检查输入 ROM 中这两处原回调指针是否与 StartMenuExitCallback 匹配；道具模式则通过 gItemsPtr 读取道具表并检查所选条目的编号，两种模式均在不匹配时停止并报错。适配其它 ROM 时，需同时核对菜单挂接位置、道具结构和其它符号地址。

两种模式均会在 PlayerNotOnBikeMoving + 0x0C 写入跳转到 Chuan 的穿墙钩子。开启穿墙并确认后，步行碰撞检查通过该钩子跳过碰撞；关闭时调用原碰撞函数，随后返回 PlayerNotOnBikeMoving + 0x14。构建前会检查此处的原始碰撞调用目标及结果转换指令，不匹配时停止并报错。该钩子沿用原项目的步行穿墙范围。

## 源码与配置

- src/：修改器逻辑、界面、输入和资源。
- src/resource_text.json：公共中文文本、各版本文本和版本号；字符串使用 charmap.txt 编码，$ 表示结束符。
- src/resource.c：资源表、作者文字和界面数据；作者文字以普通游戏字符编码保存。
- charmap.txt：字符编码与控制符映射。中文版本的姓名键盘仍支持输入英文字母和数字。
- rom_offsets.json：各目标的 ROM 符号地址、Thumb 属性、编译宏和菜单挂接偏移；适配其它 ROM 时需核对这些地址。
- build.py：构建入口，生成文本资源，直接调用 ARM 编译器、汇编器、链接器和 armips，生成 GBA 副本及链接映射文件。
- build_text.py：按 `charmap.txt` 将 JSON 文本转换为 `build/resource_text.c`。
- `build_sources.ini`：在 `[sources]` 段通过 `名称 = 路径` 添加或删除源码。路径相对于项目根目录，条目顺序也是链接顺序。支持 `;` 和 `#` 注释。`build/resource_text.c` 由脚本自动生成，请保留该条目；源码文件名不能重复。
- src/linker.lsc：链接配置。注入代码的地址由 build.py 中的 INSERT_ADDRESS 决定；ROM 区域仍从 `0x08000000` 开始；链接映射文件中，修改器代码从注入地址开始，原游戏符号保留各自的 ROM 地址。

`rom_offsets.ld`、`insert.asm` 和其他中间文件都生成在 `build/`。armips 成功后，脚本才会将 GBA 副本和链接映射文件放到项目根目录。

## 清理

```shell
python build.py clean
```

清理 `build/` 和上表列出的三个目标的输出文件，保留输入 ROM、存档和其他文件。

## 发布说明

源码仓库不附带游戏 ROM、存档或构建产物；构建工具由独立子模块提供。

