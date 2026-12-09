# Third-party notices

本仓库不打包第三方库或角色素材；运行时通过 `pip` 安装依赖，DWG 转换通过外部 LibreDWG 命令完成。下面列出格式、依赖和模板的来源。

## Formats

| 格式 | 来源 | 说明 |
|---|---|---|
| DXF | Autodesk DXF Reference | 只读写公开的 DXF 结构，不包含 Autodesk 代码 |
| Gerber RS-274X | [Ucamco Gerber Format](https://www.ucamco.com/en/gerber) | 只按规范解析 / 渲染，不包含 Ucamco 代码 |
| EasyEDA Pro V2 `.epro` | [easyeda/easyeda-file-format-v2](https://github.com/easyeda/easyeda-file-format-v2) | 按公开格式说明生成工程文件；本项目与嘉立创无关联 |

`template.epro` 是从一个空白 EasyEDA Pro 工程中清空后留下的结构模板，只包含标准图层、规则和画布记录，不包含任何原理图、PCB 图形或项目数据。

## Python dependencies

| 包 | 许可证 | 用途 |
|---|---|---|
| [ezdxf](https://github.com/mozman/ezdxf) | MIT | 读写 DXF |
| [numpy](https://numpy.org/) | BSD-3-Clause | 几何计算 |
| [Pillow](https://python-pillow.org/) | HPND | 预览图渲染 |

这些依赖不随仓库分发，由 `pip install -r requirements.txt` 安装；各自版权归其作者，完整许可证见对应发行包。

## LibreDWG

- [GNU LibreDWG](https://www.gnu.org/software/libredwg/) 使用 **GPL-3.0-or-later**。
- 本仓库只把它当作外部 `dwgread` 命令使用，没有链接或打包 LibreDWG 代码。
- 如果你把 LibreDWG 一起打包分发，需要遵守 GPL 的相应义务；只调用系统里已安装的命令则不改变本仓库的 MIT 许可。

## Sample files

- `examples/sample.dxf` 由本仓库脚本生成，只包含一个椭圆外形和一个圆孔，按 MIT 发布。
- 仓库不包含任何角色图片、STEP 模型、DWG 原图或 Gerber 生产文件。
