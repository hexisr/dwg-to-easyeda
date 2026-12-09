# DWG → DXF → EasyEDA toolkit

一组把 CAD 矢量图变成 **嘉立创EDA（EasyEDA）可导入的 DXF / `.epro` 工程**的小工具，外加一个不依赖 EDA 的 **Gerber 预览渲染器**。

原本是为一块角色轮廓 PCB 写的：原始文件是 SolidWorks 导出的 STEP + AutoCAD 的 DWG，DWG 里只有样条曲线和椭圆，嘉立创EDA 又不能直接导入 DWG。这套脚本把曲线离散、端点缝合、按零件拆图，最后生成可编辑的 DXF 和工程文件。

> 仓库里只有工具和示例，不含任何角色素材或原始工程。

## 基于什么 / 实现了什么

**基于**：公开的 CAD / PCB 数据格式和 Python 生态，不是对某个闭源工具的逆向：

- DXF（Autodesk）与 Gerber RS-274X（Ucamco）格式规范；
- 嘉立创 EasyEDA 专业版 V2 工程格式（公开说明 [easyeda-file-format-v2](https://github.com/easyeda/easyeda-file-format-v2)）；
- `ezdxf`（MIT）读写 DXF，`numpy`（BSD-3）做几何计算，`Pillow`（HPND）做预览渲染；
- 可选：LibreDWG 的 `dwgread` 把 DWG 转成 DXF（GPL-3.0，外部命令，仓库不打包）。

**实现**：

- DXF 样条 / 椭圆离散 → 端点聚类缝合 → 闭合环 / 开口链；
- 按包含关系拆分外环与孔，生成总图 DXF 和分件 DXF；
- 生成 EasyEDA `.epro` 工程（Document 层）；
- RS-274X Gerber 解析 + PNG 预览（顶层 / 底层）；
- 最小示例 `examples/sample.dxf` 和 CLI 参数。

---

## 流程

```
DWG ──(LibreDWG dwgread / 任意 CAD 导出)──▶ DXF
DXF ──stitch_dxf.py──▶ geom.npz          # 离散样条/椭圆，按端点缝合成闭合环
geom.npz ──build_dxf.py──▶ combined.dxf + parts/*.dxf + preview.png
combined.dxf ──build_epro.py──▶ project.epro
Gerber 目录 ──gerber_preview.py──▶ preview_top.png / preview_bottom.png
```

两个 DXF 输出都能直接用：

- **`combined.dxf`**：所有轮廓按 `BOARD` / `HOLES` / `CIRCLES` 分图层，导入 EasyEDA 后把需要的那条外轮廓右键「转为板框」，孔右键「转为挖槽区域」；
- **`parts/Pxx_*.dxf`**：每个外轮廓单独一份，坐标已归零，适合一次只做一块板。

`.epro` 里所有轮廓都放在 **Document 层**（不是板框层），打开后自己选一条转板框，避免多零件图里自动把错误的环当成板框。

---

## 安装

```bash
pip install -r requirements.txt
```

需要 Python 3.9+、`numpy`、`Pillow`、`ezdxf`。

DWG 本身不解析；先用 [LibreDWG](https://www.gnu.org/software/libredwg/) 的 `dwgread` 转成 DXF，或者在任意 CAD 里另存为 DXF（R2000 及以上）。

---

## 用法

### 1. DXF → geom.npz

```bash
python stitch_dxf.py drawing.dxf -o out/geom.npz
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `-o, --out` | `geom.npz` | 输出文件 |
| `--tol` | `0.02` | 端点聚类容差（图纸单位，通常是 mm） |

只处理 `SPLINE` 和 `ELLIPSE`。如果图纸里还有 `LINE` / `LWPOLYLINE`，先删掉或在 CAD 里炸开成样条，否则它们不会参与缝合。

### 2. geom.npz → DXF

```bash
python build_dxf.py out/geom.npz -o out
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `-o, --out` | `out` | 输出目录 |
| `--eps` | `0.03` | 折线简化容差（mm） |
| `--main-area` | `200` | 面积大于此值（mm²）的外环算「板」，小于的算圆孔/圆盘 |

输出：

```
out/combined.dxf
out/parts/P01_100x60mm.dxf
out/parts/index.json
out/preview.png
```

### 3. DXF → EasyEDA `.epro`

```bash
python build_epro.py out/combined.dxf -o out/project.epro --title "My board"
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `-o, --out` | `project.epro` | 输出工程 |
| `--template` | 同目录 `template.epro` | 空白 EasyEDA 模板 |
| `--title` | `EasyEDA import` | 工程名 |

生成的是 EasyEDA 专业版 V2 工程格式，按 [easyeda-file-format-v2](https://github.com/easyeda/easyeda-file-format-v2) 写。**没有在嘉立创EDA 客户端里实测打开过**（开发机没装）；如果报格式错误，直接用 `combined.dxf` 导入，效果一样。

### 4. Gerber 预览

```bash
python gerber_preview.py path/to/gerbers -o out/gerber
python gerber_preview.py path/to/gerbers --info      # 只打印各层尺寸
```

自动识别 EasyEDA / 嘉立创导出的文件名：

```
Gerber_BoardOutlineLayer.GKO
Gerber_TopLayer.GTL
Gerber_TopSilkscreenLayer.GTO
Gerber_BottomLayer.GBL
Gerber_BottomSilkscreenLayer.GBO
```

输出 `preview_top.png` 和 `preview_bottom.png`（铜=红/蓝，丝印=黑/灰，板框=绿）。纯 Pillow 栅格化，不需要装 KiCad 或 Gerber 查看器。

---

## 示例

仓库自带一个最小示例（100×60 mm 椭圆外形 + Ø20 mm 圆孔）：

```bash
python stitch_dxf.py examples/sample.dxf -o out/geom.npz
python build_dxf.py out/geom.npz -o out
python build_epro.py out/combined.dxf -o out/project.epro --title "Sample"
```

预期输出：

```
curves: 2
closed loops: 2
loops: 2  board parts: 1  circles: 0
combined: out/combined.dxf
contours: 2
wrote: out/project.epro
```

---

## 实现要点

- **样条离散**：按 DXF 的 `SPLINE` 控制点/节点/权重做 NURBS 求值；椭圆按参数方程展开成 240 段。
- **端点缝合**：把端点按 `--tol` 网格聚类，再在图上走链；闭合链成为环，开口链单独保留并在 DXF 里画到 `CENTER` 层。
- **Nesting**：用「面积最小的包含环」建父子树，按深度奇偶判断外环/孔；同一外环下的孔归到该零件。
- **去重**：按包围盒 + 面积丢弃重复环，避免同一轮廓被导出两次。
- **单位**：DXF 写入 `$INSUNITS = 4`（mm），`$MEASUREMENT = 1`，导入后 1 单位 = 1 mm。
- **EPRO**：模板里的标准图层 / 规则 / 画布记录保留，几何只写 `POLY`，全部放 Document 层。

---

## 限制

- 只处理 `SPLINE` / `ELLIPSE`；`LINE`、`ARC`、`LWPOLYLINE` 需要先在 CAD 里转换。
- 不做自动排版 / 拼板；`--main-area` 只是简单阈值。
- 端点缝合假设曲线端点能接上；断口大于 `--tol` 的会留在 `CENTER` 层，需要手工处理。
- `.epro` 格式按公开规范生成，未在 EasyEDA 客户端实测；DXF 路径是稳的。

---

## 引用与第三方

依赖、格式规范和 `template.epro` 的来源说明见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

本项目不是 EasyEDA / 嘉立创官方工具，与嘉立创无关联；`.epro` 生成器按公开格式规范实现。

## License

MIT
