# 战雷局域网飞行仪表盘

基于 War Thunder 本地公开游戏遥测接口（8111）的 Python 项目，包含中文飞行仪表网页和独立的三维模型预览。遥测与网页服务使用 Python 3 标准库，地图图片提取和识别使用 NumPy 与 Pillow。

## 启动

双击 `启动战雷仪表盘.cmd`，或在本目录运行：

```powershell
python war_thunder_lan.py
```

本机访问 `http://127.0.0.1:8112/`。局域网设备使用控制台打印的主机 IP 和端口访问。关闭启动窗口可停止服务。

从 GitHub 克隆后可以直接启动仪表盘。仓库包含源码和自建示例模型，`data/` 中的游戏资源导出、地图绑定和对局记录，以及 `tools/` 中的本地解码器，都在本机保存。没有地形库时，三维页显示自建地形。

需要参考图识别或运行全部回归测试时，安装 `python -m pip install numpy Pillow`。需要生成游戏地形与参考图库时，可从 [oozextract](https://github.com/lvlvllvlvllvlvl/oozextract) 构建 `unoodle.exe` 并放到 `tools/`，再运行下文的导出命令。

## 目录结构

| 位置 | 用途 |
|---|---|
| `启动战雷仪表盘.cmd`、`war_thunder_lan.py` | Windows 一键启动与命令行入口 |
| `wt_dashboard/` | 遥测服务、地图识别、预览模板与离线导出工具 |
| `wt_dashboard/web/` | 仪表盘网页 |
| `data/map_catalog.json`、`data/map_observations.json` | 地图绑定与对局观察记录 |
| `data/map_samples/`、`data/map_references/` | 对局样本与地图识别参考图库 |
| `data/terrain_models/` | 地形索引、网页预览网格与完整模型 |
| `examples/` | 独立预览网页和 OBJ、PLY 示例网格 |
| `tools/` | 解码器与 `ooz` 源码 |
| `tests/` | 离线回归测试 |

以下命令在项目根目录运行。程序默认路径集中在 `wt_dashboard/paths.py`。

## 已完成

- Python HTTP 服务与局域网网页访问，支持断线重试。
- 中文六联飞行仪表，空速 km/h、高度 m、垂直速度 m/s，含姿态球和航向表。
- 飞行参数、发动机详情、燃油、机体操纵和座舱指示灯。
- 游戏公开地图、任务信息和消息展示。
- 服务端事件推送与数据变化检测，实际采样速度受游戏接口响应限制。
- 自适应网页布局，先前已通过桌面及小窗口布局测试。
- 三维地形示例，支持表面、网格和顶点显示，以及旋转、缩放。
- OBJ 和 ASCII PLY 三角网格导入导出，已通过示例网格往返读写测试。
- 指定的本地模型文件发生变化时自动重载，加载异常时保留缓存。
- Dagor 地图容器文件头识别，已确认三个本地样本为 `DBLD3x64`、`DaEditorX ver 5.0`。
- 地图图像 SHA-256 识别、本地名称目录，以及已登记地图的三维模型自动加载和切换。
- 采样诊断：各接口目标周期、实测周期、响应延迟、数据年龄及累计失败数；网页连接中断提示。
- 地图图像服务端缓存，多个客户端共用同一份地图图像。
- 真实对局验证（2026-12-06）：连续采样约 36 秒，六个接口均无错误；`state` 572 次、`indicators` 570 次、`map_objects` 570 次，高频接口最近实测周期多为 47–63 ms。已登记西西里岛（卡塔尼亚）地图图像，资源目录含 `sicily.bin`（14,555,202 字节，DBLD3x64）。
- 在 `p-51_a-36` 实机遥测样本中，`speed` 为 155.554825（与 IAS 560 km/h 除以 3.6 一致），`altitude_hour` 为 6819.976074（与 H 2079 m 换算英尺一致），`vario` 为 -79.951103（与 Vy -79.9 m/s 一致）。其他机型仍待校验。
- 并行采样：状态、座舱仪表、地图对象各自独立采集，低频接口共用一个采集线程，每个接口独立退避。`--serial-telemetry` 可切换到串行模式。
- 2026-12-06 实际游戏测试：三路独立试验 10 秒无错误，中位周期 35.7–36.6 ms；正式服务 20 秒测得状态 35.9 ms、座舱 37.2 ms、地图对象 34.8 ms（中位数），三路各有 1 次错误，95 分位周期 53.7–55.4 ms。
- Dagor 容器索引器已通过安装目录内全部 162 个关卡验证，均识别出 `lmap`（`lndm` 版本 4），顶点缓冲采用 Oodle 压缩。西西里岛真实地形现已导出：LOD 0 为 256851 个顶点、475726 个三角面；LOD 1 经 256 m 顶点聚类生成 29379 个顶点、58479 个三角面的浏览器预览模型。地图目录已关联预览模型。
- 再次实测 15 秒，三路高频接口各采样约 354 次，无请求错误，中位周期约 48 ms，实际周期随游戏负载波动。
- 离线自动化回归测试：地图匹配、模型缓存与回退、遥测诊断、关卡块边界校验。

## 未完成或数据不可用的功能

| 项目 | 当前情况 |
|---|---|
| 游戏原始三维地形 | 已导出 162 个关卡的网页预览，完整精度模型已导出西西里岛 LOD 0 |
| 地图名称识别 | 支持 SHA-256 和感知哈希。匹配结果有歧义时可手动绑定 |
| 武器计数相关显示 | 字段因机型而异，页面存在占位项，部分计数器仅显示原始值 |
| 无线电高度等仪表原始值 | 单位和换算需按具体机型核实 |
| 部分模式的 8111 连接稳定性 | 曾出现端口监听但 HTTP 连接被关闭的现象，重试机制已加入，原因尚未完全确定 |
| 30 ms 实际每项刷新周期 | 当前程序配置为目标间隔，未证明每个接口都能稳定达到该速度 |

## 后续可优化

- 进一步测量服务响应时间、浏览器绘制耗时和资源占用，补充离线日志及异常诊断。
- 增加浏览器连接状态和数据新鲜度提示，改善连接中断时的体验。
- 校验各机型非武器飞行仪表字段的实际单位，减少机型差异引起的读数偏差。
- 优化窄屏中文排版、字体缩放、触控交互及无数据状态。
- 增加独立的标准网格格式验证与渲染性能测试，改善较大自建模型的浏览和内存占用。
- 补充自动化启动检查、单位换算测试和离线模拟数据测试。

## 自动识别地图与匹配模型

地图识别以公开接口 `/map.img` 的原始字节 SHA-256 为依据，登记后可在主地图、任务页和三维页显示名称。进入对局并启动仪表盘后，保存地图图像并登记对应的模型：

```powershell
Invoke-WebRequest http://127.0.0.1:8112/api/map -OutFile current_map.png
python -m wt_dashboard.map_catalog current_map.png --name "地图名称" --model "data/terrain_models/sicily_preview.ply"
```

将模型参数替换成对应地图的网格。省略 `--model` 可只登记名称。默认目录文件是 `data/map_catalog.json`，其中的相对模型路径以该文件所在目录为基准。服务会重新读取目录并在地图切换时匹配模型。也可通过 `--map-catalog` 指定其他目录文件。查不到模型时显示自建示例地形。`--terrain-model` 指定的模型优先。

任务页的遥测采样诊断展示目标间隔、实测间隔、响应延迟、数据年龄与错误次数。离线回归测试：

```powershell
python -m unittest discover -v
```

## 三维预览单独使用

生成示例网格及独立预览网页：

```powershell
python -m wt_dashboard.terrain_preview -o examples/terrain_preview.html --export-obj examples/terrain_sample.obj --export-ply examples/terrain_sample.ply
```

预览自己的标准三角面模型：

```powershell
python war_thunder_lan.py --terrain-model examples/terrain_sample.ply
```

三维预览是独立的模型查看功能。自建示例模型仍可使用，同时西西里岛的原始游戏地形已经通过离线解析成功导出。

## 自动收录新地图

首次遇到的对局地图会用 `/map.img` 的 SHA-256 查询已收录记录。新图像会与从游戏地图纹理包提取的参考图库比较。先检查参考图 SHA-256，再用 pHash、dHash 和缩小后的 RGB 图像差异判断经过压缩或缩放的图像。匹配结果明确时，程序在对局中写入地图目录并加载对应的三维模型。若结果有歧义，程序会保存对局图像和观察时间，供回放确认或手动绑定。

参考图库位于 `data/map_references/`，包含两个 `locations_maps` 纹理包中的 467 张 PNG，其中 464 张关联到 154 个三维关卡。该目录中的 `index.json` 记录每张图片的来源、分辨率、关卡 ID 和哈希。游戏资源更新后可以重新生成图库。提取和图片匹配使用 NumPy 与 Pillow。

```powershell
python -m wt_dashboard.map_image_catalog "E:\SteamLibrary\steamapps\common\War Thunder"
```

默认游戏路径可通过 `--game-dir` 指定。已收录的地图在重启后直接复用。

## 实时三维飞行显示

三维地形页根据图片哈希匹配出的关卡 ID 加载模型。若参考图库没有可确认的匹配，可在三维页选择对应模型并点击“绑定当前地图”。

三维地形页自动模式会使用当前地图的公开遥测范围，将自机的归一化地图位置换算为地形 XYZ 坐标，并使用飞行状态高度与座舱俯仰、横滚、航向绘制自机。公开地图对象中带有位置的其他飞机使用友军、敌军或小队颜色显示，缺少高度字段时以地图平面标记展示。飞机层独立于地形画布刷新，以降低实时绘制开销。

## 全部地图地图库

已从游戏安装目录导出全部 162 个关卡的网页预览 PLY，最新低面数版本累计 1,554,304 个三角面，占用约 69 MB。启动仪表盘并打开“三维地形”页，地图下拉列表可直接选择任意已导出关卡，也可切换回当前对局自动匹配模式。

重新生成或补齐模型（文件未变化时自动复用）：

```powershell
python -m wt_dashboard.export_all_maps "E:\SteamLibrary\steamapps\common\War Thunder\levels"
```

输出目录为 `data/terrain_models/`，`index.json` 记录每个关卡的模型路径、顶点与面数、LOD、降采样间距以及状态。每份预览模型限制在 12,000 个三角面以内。旧版 ooz 首轮导出 123 张地图，另 39 张使用 [oozextract v0.5.7](https://github.com/lvlvllvlvllvlvl/oozextract) 编译的 `tools/unoodle.exe` 成功导出。新版解码器现在是默认值。批处理索引与 162 份 PLY 文件已逐一验证，四张不同类型地图的 HTTP 预览接口通过测试。

## Dagor 游戏地形导出

导出完整网格与单独的降采样网格（输出为米制 XYZ 坐标）：

```powershell
python -m wt_dashboard.dagor_mesh "E:\SteamLibrary\steamapps\common\War Thunder\levels\sicily.bin" data/terrain_models/sicily_lod0.ply --lod 0
python -m wt_dashboard.dagor_mesh "E:\SteamLibrary\steamapps\common\War Thunder\levels\sicily.bin" examples/sicily_lod1_256m.ply --lod 1 --spacing 256
```

预览模型使用 256 m 顶点聚类来降低网页渲染开销，完整模型保留原始 LOD 0 三角面。脚本支持 OBJ 和 ASCII PLY。当前验证覆盖 `lndm` v4、Oodle 压缩和未压缩 16/32 位三角面索引。内置独立解码器 `tools/ooz.exe` 由 [ooz 公开源码](https://github.com/powzix/ooz) 编译，源文件位于 `tools/ooz-source`。格式依据为 [DagorEngine 官方公开源码](https://github.com/GaijinEntertainment/DagorEngine)。使用现有 MSVC x64 Developer Command Prompt 在源码目录执行 `cl /O2 /EHsc /std:c++17 /D_CRT_SECURE_NO_WARNINGS /FI sys/stat.h kraken.cpp bitknit.cpp lzna.cpp stdafx.cpp /Fe:ooz.exe` 可复现构建。

## 归档与验证

项目文件集中存放在 `WarThunder-Dashboard`。启动脚本按自身所在目录查找主程序，主程序按自身所在目录查找网页和默认地形模型。历史测试包括实际游戏接口查询、模拟重连、事件推送测试、网页语法及布局验证、标准网格往返读写。实际游戏接口行为会随游戏版本、模式和机型而变化。
