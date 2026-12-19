# DWG 通用兼容转换工具

把原始 DWG 拖到程序上，在原图旁生成一份 `_兼容.dwg`。适用于 SolidWorks 等软件导出的工程图在另一套 CAD 中出现尺寸箭头、引线或角度标注显示异常的情况。支持批量转换，图纸在本机处理。

**[下载 Windows x64 便携版 ZIP](https://github.com/Aiharayuzu-33/dwg-compat/releases/latest/download/dwg-compat-windows-x64.zip)** · [版本记录与校验文件](https://github.com/Aiharayuzu-33/dwg-compat/releases/latest) · [反馈问题](https://github.com/Aiharayuzu-33/dwg-compat/issues)

## 下载与部署

需要 Windows x64 和本机可用的 AutoCAD 后台引擎 `accoreconsole.exe`。已在 Windows 11、AutoCAD 2026 上测试。只安装 CAXA 无法运行转换。接收方可以用自己的 CAD 打开生成的 DWG。

1. 先确认 AutoCAD 已安装、激活并能正常打开图纸。
2. 下载上面的 `dwg-compat-windows-x64.zip`。发布页内的 `Source code` 供开发者使用。
3. 右键 ZIP 选择“全部解压”，打开 `DWG-Compat` 文件夹。两个程序共用 `_internal`，请保留整个目录。无需另装 Python、SolidWorks 或插件。
4. 先拿一份可信的测试 DWG 试转。需要桌面入口时，为下面两个程序创建快捷方式。升级时解压到新目录后更新快捷方式。

| 启动哪个程序 | 适用场景 |
| --- | --- |
| **DWG 通用兼容转换工具.exe** | 日常使用。对符合规则的 SW 图纸增强线宽，轮廓 0.50 mm，标注和细线 0.18 mm。未匹配的图纸保留原线宽。 |
| **保留原线宽.exe** | 已按客户或企业标准设置线宽的图纸。执行同样的标注转换，跳过线宽增强。 |

两个模式都会开启副本的线宽显示。匹配依据、可能误判的情况与处理边界见下文。

**保留原图。** 分解后的尺寸失去关联性。设计变更请改原图，再生成新副本。工具不能补回源文件本来就缺失的轮廓。

## 使用

1. 双击程序选择一张或多张 DWG，或将原图拖到程序图标或快捷方式上。
2. 等待后台转换与重开检查。结果保存在原目录，例如 `底板_兼容.dwg`。重名时依次生成 `底板_兼容_02.dwg`、`底板_兼容_03.dwg`。编号在不同输出版本之间共用。
3. 在接收方软件中打开结果，检查文字、尺寸箭头、公差框、线型、比例和打印预览。用于加工时，请再量一个已知长度，检查轮廓闭合与曲线识别。标注线和图框仍在副本中，请只选实际加工轮廓。

默认输出 DWG 2013。接收软件只能打开旧格式时，可指定 2010 或 2007。每次都从原始 DWG 开始。文件名以 `_兼容`、`_compat` 或 `_CAXA` 结尾的文件，包括带编号的副本，都会被拒绝。同批重复路径只处理一次。出现错误时停止后续文件，保留已通过检查的副本。

## 形位公差框与引线

遇到框线分离，先在原始 DWG 中核对同一处。SW 工程图可在[文档属性 → 注解 → 形位公差](https://help.solidworks.com/2025/Chinese-Simplified/SolidWorks/sldworks/HIDD_Options_gtol.htm)查看引线连接端和直线、折弯设置。对容易错位的标注，可以试着明确指定左端或右端，在测试副本中比较两种引线样式的导出结果。

程序会在分解前检查部分顶层 [LEADER 引线](https://help.autodesk.com/view/ACD/2026/ENU/?guid=GUID-396B2369-F89F-47D7-8223-8B7FB794F9F3) 与 [TOLERANCE 框](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-DXF/files/GUID-ADFCED35-B312-4996-B4C1-61C53757B3FD.htm)。若公差引线缺少有效的框引用，或记录的偏移量为零或缺失但末端不同于框插入点，结果会提示原图引线句柄。JSON 的 `frame_checks` 包含完整列表。

插入点未必就是可见框边。右侧连接、旋转框和特殊样式可能触发提醒。已变成普通线段、嵌套在块中或使用其他对象类型的引线可能无法识别。请按原设计核对，程序不会移动公差框、按距离猜测配对或自动补线。

## 线宽

默认 `--lineweights auto`。对具有特定 SW 标注块，并同时具有 0 层、颜色号 7、显式 Continuous 线型与 0.25 mm 线宽的轮廓候选对象的图纸，启用以下规则。

- 将匹配的直线、圆弧、圆、椭圆、样条、无几何宽度的轻量多段线设为 **0.50 mm**。
- 对分解生成的线条和标注、可识别的中心线和虚线、部分 SW 符号块参照及填充、公差框等，将未显式指定线宽或线宽不超过 0.25 mm 的匹配对象设为 **0.18 mm**。保留受保护对象和块内定义。不会把轮廓改成带几何宽度的多段线。
- 这是按导出特征匹配的规则。与轮廓具有相同特征的辅助线也可能被选中。自定义图层、颜色或导出模板可能不匹配。对有特殊制图要求的图纸使用 `--lineweights preserve` 跳过增强。

两种模式都在副本中开启 `LWDISPLAY`。保存后按对象句柄复核参与增强的线宽，同时检查显示开关。报告里的线宽项数只统计本次规则匹配并核验的对象。其他对象可能仍按图层、块定义或软件默认值显示。

如果屏幕上粗细不明显，先选中一条轮廓线查看对象属性。AutoCAD 可检查 [线宽显示和显示比例](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Core/files/GUID-1BB43E62-DF93-494E-ACF2-55824ACD5130.htm)。CAXA 可检查线宽显示设置。打印前另查打印样式和预览。SW 源头可核对 [工程图文档属性中的线型与厚度](https://help.solidworks.com/2025/chinese-simplified/SolidWorks/sldworks/HIDD_OPTIONS_LINE_FONT.htm) 及 [DWG 导出选项中的线型映射](https://help.solidworks.com/2025/english/SolidWorks/sldworks/r_dxf_dwg_export_options.htm)。

## 常见问题

- **未找到引擎**。在 AutoCAD 安装目录查找 `accoreconsole.exe`。在 Windows 搜索“编辑账户的环境变量”，新建用户变量 `DWG_COMPAT_CORE`，填入该文件的完整路径，不加引号。重新登录后再运行。未安装该引擎时，仅解压这个工具无法完成转换。
- **打开程序报错或找不到 LSP**。检查是否完整解压、保留了 `_internal`。请勿混用不同版本的程序与配套文件。
- **如何核对下载包**。本版程序未做代码签名。可从同一发布页下载 `SHA256SUMS.txt`，在下载目录打开 PowerShell，运行 `Get-FileHash .\dwg-compat-windows-x64.zip -Algorithm SHA256` 对比结果。校验不符请停止使用。
- **如何反馈**。请附上软件版本、所用入口、报错与脱敏后的复现步骤。请勿上传客户图纸、账号信息或私人路径。卸载时删除解压目录和快捷方式即可。

## 从源码运行

Windows，Python 3.10 或更高版本，已安装且可正常运行的 AutoCAD 后台引擎。开发环境使用 AutoCAD 2026。DWG 输入只需要 Python 标准库，桌面模式需包含 Tk。程序自动查找 `accoreconsole.exe`，也可把环境变量 `DWG_COMPAT_CORE` 设为可信引擎的绝对路径。

将 `dwg_compat.py` 和 `dwg_compat.lsp` 放在一起。以下 PowerShell 命令中的 `python` 可以替换为本机解释器的完整路径。

```powershell
python -I -B .\dwg_compat.py --check --json
python -I -B .\dwg_compat.py
python -I -B .\dwg_compat.py ".\底板.dwg" ".\支架.dwg"
python -I -B .\dwg_compat.py --format 2010 --json ".\底板.dwg"
```

自建 Windows 快捷方式时，目标为 `pythonw.exe`，参数用 `-I -B "程序的完整路径\dwg_compat.py"`，可在末尾加 `--format 2007`。拖入 DWG 会把路径追加到参数末尾。`--check` 只检查引擎路径和 LSP 完整性。`--json` 不弹窗，返回每份副本的路径、转换和跳过分类、图元计数、原始与输出版本、活动布局、插入单位及提醒。成功退出码为 0，运行失败为 1。

## 处理边界

| 对象或情况 | 处理方式 |
| --- | --- |
| 模型空间、图纸布局 | 按目标对象所在空间处理。完成后返回原活动选项卡。 |
| 尺寸、普通引线、多重引线、SW 角度标注块 | 只在临时副本上分解顶层对象。角度块限定为 `SW_ANGORDINATE_DIMENSION_*`。 |
| 锁定、全局冻结、关闭的图层，隐藏对象 | 跳过并报告。视口单独冻结和特殊可见性设置仍需人工检查。 |
| 识别到的注释性对象、带属性或非均匀缩放的特殊标注块 | 保留并提示，减少丢失比例表达或属性的风险。 |
| 普通块、图框、表格、公差框、填充、曲线 | 保留，不递归分解。检查已插入普通块的定义中是否仍有尺寸或引线。 |
| 字体、外参、底图 | 检查文字样式中的显式 SHX 引用、块表外参和部分顶层底图。不替换字体，不绑定参照，不打包文件。 |
| 代理对象、嵌入对象、遮罩、样条和椭圆 | 按能识别的顶层对象提示复核。曲线不离散化，单位不缩放。 |

后台在临时目录打开副本，依赖原目录的相对参照和本地字体可能无法解析。字体提示也可能来自未使用的样式。未出现提示仍需在接收方检查字体、线型、外参、打印样式和布局。涉及多份依赖时可在原图目录使用 [AutoCAD 电子传递](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Core/files/GUID-DD451786-5D5A-42A5-92D5-943CE9D66016.htm) 核对要附带的文件。参见 [Autodesk 分解命令说明](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Core/files/GUID-E98BCEF4-DED6-48A6-87EB-10FE87188083.htm) 了解分解对比例、属性和线型的影响。

转换前后检查 28 类顶层图元的数量，扣除已明确分解的对象后若有减少则停止。核对输出文件头，重开后再比对计数、活动布局与插入单位。DWG 输入还会复核源文件内容和输出复制结果。数量检查无法判断坐标、字形、关联性或打印效果是否完全一致。

## 仅源码支持的实验接口

公开下载版的两个程序都接收已导出的 DWG。SolidWorks 用户先另存为 DWG，多页图纸请逐张导出。源码中的 `--sw-project` 只供已有匹配的 SW 2025 自动化项目和 COM 依赖的开发者试验，相关项目与依赖未随本仓库提供。此接口未经完整实机验收，可能令 SW 出现未保存标记。

## 自行打包

使用包含 Tcl/Tk 的 Windows x64 Python 3.13，在源码目录的 PowerShell 中运行以下命令。构建结果在 `dist`，只需分发 ZIP 和校验文件。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -I -B .\build_windows.py
```

本项目代码采用 [MIT 许可](LICENSE)。下载包所含第三方运行组件的许可见包内 `licenses` 目录。AutoCAD 及其授权由使用者自行准备。

## 回归测试

```powershell
python -I -B .\test_dwg_compat.py -v
```

上述测试不启动 CAD。实机测试另需将 `DWG_COMPAT_TEST_DWT` 设为可信的标准 `acadiso.dwt` 路径，使用含两个布局及 Annotative 标注样式的模板，再运行 `python -I -B .\test_autocad.py -v`。测试在临时目录创建图纸，不修改模板。修改 LSP 时复核内容，并同步更新 Python 中的 SHA-256 校验值，按 LF 换行且去掉末尾空白后计算。
