# ChemDraw AppleScript 字典检查报告（M2 Step 1）

- 检查日期：2026-12-16
- 目标应用：`/Applications/ChemDraw 22.0.0.app`（`com.perkinelmer.ChemDraw.22`，22.0.0.22）
- 字典文件：`/Applications/ChemDraw 22.0.0.app/Contents/Resources/ChemDraw.sdef`
- 检查性质：只读；未修改应用资源

## 1. 读取方式说明

- 本机未安装完整 Xcode（`/usr/bin/sdef` 报错：`xcode-select: error: tool 'sdef' requires Xcode, but active developer directory '/Library/Developer/CommandLineTools' is a command line tools instance`），因此无法使用 `sdef` 命令导出字典。
- 改用只读方式直接读取应用包内由 `Info.plist` 的 `OSAScriptingDefinition`（`ChemDraw.sdef`）指定的 XML 字典文件（398 行，24,436 字节），并解析 `command` / `class` 声明。
- 证据级别：以下引用均为 `ChemDraw.sdef` 原文（随包文档层面，【随包文档确认】）；词典未枚举运行时取值的地方标为【待运行时验证】。

## 2. `open` 命令声明

sdef 原文：

```xml
<command name="open" code="aevtodoc" description="Open a document.">
    <direct-parameter description="The file(s) to be opened.">
        <type type="file" list="yes"/>
    </direct-parameter>
    <parameter name="as" code="fltp" type="text" optional="yes" description="The file type used to interpret the file -- see the popup menu in the Open dialog for a list of permissible types"/>
</command>
```

要点：

- 直接参数为 `file` 类型，`list="yes"`，可一次传入多个文件。
- 可选参数 `as`（code `fltp`，类型 `text`）：说明为“用于解释文件类型的文件类型——参见 Open 对话框弹出菜单中的允许类型列表”。
- **字典未枚举 `as` 的合法取值**。若不传 `as`，由 ChemDraw 根据扩展名/内容自动判断格式。
- 应用在 `application` 类中声明 `responds-to name="open"` → `cocoa method="handleOpenScriptCommand:"`。
- 相关典型 AppleScript 写法（待运行时验证）：
  - `open POSIX file "/path/to/file.cdxml"`
  - `open {POSIX file "/path/a.cdxml", POSIX file "/path/b.cdxml"}`
  - `open POSIX file "..." as "<类型>"`（`as` 取值待验证）

## 3. `save` 命令声明

sdef 原文：

```xml
<command name="save" code="coresave" description="Save a document.">
    <direct-parameter type="specifier" description="The document(s) or window(s) to save."/>
    <parameter name="in" code="kfil" type="file" optional="yes" description="The file in which to save the document.">
        <cocoa key="File"/>
    </parameter>
    <parameter name="as" code="fltp" type="text" optional="yes" description="The file type or MIME type of the document in which to save the data -- see the popup menu in the Save As dialog for a list of permissible types">
        <cocoa key="FileType"/>
    </parameter>
</command>
```

要点：

- 直接参数为 `specifier`（要保存的文档/窗口）。
- `in`（code `kfil`，类型 `file`，可选）：保存目标文件路径。
- `as`（code `fltp`，类型 `text`，可选）：要保存成的文档类型；描述明确写为 **“file type or MIME type”**，并指向 Save As 对话框的弹出菜单。Cocoa key 为 `FileType`。
- **字典未枚举合法的文件类型/ MIME 字符串**，属于【待运行时验证】。
- `document` 与 `window` 类都声明了 `responds-to name="save"` → `cocoa method="handleSaveScriptCommand:"`。

### 3.1 “save as 是否支持指定文件格式”

- 支持：`save ... in <file> as <text>` 的参数明确接收“文件类型或 MIME 类型”。
- 可用取值不在字典中给出，需要从应用元数据/资源及运行时实验确认。

### 3.2 已从应用元数据/二进制中发现的候选格式标识符

以下标识符不是从 sdef 得到的，而是本机只读检查 Info.plist 的 UTI 声明与 `ChemDrawBase` / `ChemDrawUI` 二进制字符串得到，需运行时验证才能确认 `save ... as` 是否接受：

| 格式 | 候选 MIME 类型 | 候选 file type / UTI | 证据位置 |
| --- | --- | --- | --- |
| CDXML | `chemical/x-cdxml` | `com.perkinelmer.cdxml`、`com.cambridgesoft.cdxml` | Info.plist UTExportedTypeDeclarations；ChemDrawBase/ChemDrawUI 字符串 |
| MOL | `chemical/x-mdl-molfile`（另有 `chemical/x-mdl-molfile-v3000`） | `com.mdli.molfile`、`com.perkinelmer.external.mdl3000` | Info.plist 导入类型；ChemDrawBase 字符串 |
| SDF | `chemical/x-mdl-sdfile`（另有 `chemical/x-mdl-sdfile-v3000`） | `com.mdli.sketchfile`、`com.perkinelmer.external.sdf3` | Info.plist 导入类型；ChemDrawBase 字符串 |
| PDF | `application/pdf` | `com.adobe.pdf` | Info.plist CFBundleDocumentTypes；ChemDrawBase 字符串 |

注意：`chemical/x-mdl-sdfile` 等 MIME 字符串已在二进制中出现，但“出现在二进制中”不等于 `save ... as` 一定接受；必须在测试副本上逐个运行时验证并记录真实结果，不能凭名称假定成功。

## 4. `document` 对象的关键属性与元素

sdef 原文（节选 `class name="document"`，`cocoa class="CDDocument"`）：

```xml
<class name="document" code="docu" description="A document" plural="documents">
    <cocoa class="CDDocument"/>
    <element type="imported picture"><cocoa key="pictures"/></element>
    <element type="atom"/>
    <element type="bond"/>
    <element type="arrow"/>
    <element type="curve"/>
    <element type="caption"/>
    <element type="object"/>
    <element type="molecule"/>
    <property name="name" code="pnam" type="text" access="r" description="Its name.">
        <cocoa key="displayName"/>
    </property>
    <property name="modified" code="imod" type="boolean" access="r" description="Has it been modified since the last save?">
        <cocoa key="isDocumentEdited"/>
    </property>
    <property name="file" code="file" type="file" access="r" description="Its location on disk, if it has one.">
        <cocoa key="fileURL"/>
    </property>
    <property name="autosave" code="SAVE" access="r" type="boolean" description="Does the document save without asking?"/>
    <property name="background color" code="pbcl" type="RGB color" description="The background color setting"/>
    <property name="bold width" code="BldW" type="integer" description="The bold width setting (1440ths of an inch)"/>
    <property name="bond spacing" code="BdSp" type="integer" description="The bond spacing setting (percent)"/>
    <property name="caption font" code="ttFT" type="text" description="The default font for captions"/>
    <property name="caption size" code="ttFS" type="integer" description="The default font size for captions (20ths of a point)"/>
    <property name="chain angle" code="ChAn" type="integer" description="The chain angle setting (degrees)"/>
    <property name="crosshair visible" code="XVis" type="boolean" description="Is the crosshair visible?">
        <cocoa key="crossHairVisible"/>
    </property>
    <property name="current template" code="CurT" type="integer" description="The template currently being edited"/>
    <property name="fixed length" code="FixL" type="integer" description="The fixed length setting (1440ths of an inch)"/>
    <property name="foreground color" code="FGCr" type="RGB color" description="The foreground color setting"/>
    <property name="fractional widths" code="FrWd" type="boolean" description="The fractional widths setting"/>
    <property name="hash spacing" code="HshS" type="integer" description="The hash spacing setting (1440ths of an inch)"/>
    <property name="id" code="ID  " type="integer" access="r" description="The unique identifier of the document.">
        <cocoa key="hash"/>
    </property>
    <property name="is templates" code="tplD" type="boolean" access="r" description="Is the document a templates document?"/>
    <property name="label font" code="lbFT" type="text" description="The default font for atom labels"/>
    <property name="label size" code="lbFS" type="integer" description="The default font size for atom labels (20ths of a point)"/>
    <property name="line width" code="LinW" type="integer" description="The line width setting (1440ths of an inch)"/>
    <property name="magnification" code="Magn" type="integer" description="The magnification level, in percent, from 1-999"/>
    <property name="margin width" code="MrWd" type="integer" description="The margin width setting (1440ths of an inch)"/>
    <property name="number of templates" code="NumT" type="integer" access="r" description="The number of templates in the document"/>
    <property name="rulers visible" code="RVis" type="boolean" description="Are the rulers visible?"/>
    <property name="selection" code="sele" type="selection-object" description="The current selection"/>
    <property name="window" code="wind" type="window" access="r">
        <cocoa key="windowForSheet"/>
    </property>
    <responds-to name="close"><cocoa method="handleCloseScriptCommand:"/></responds-to>
    <responds-to name="print"><cocoa method="handlePrintScriptCommand:"/></responds-to>
    <responds-to name="save"><cocoa method="handleSaveScriptCommand:"/></responds-to>
    <responds-to name="clean"><cocoa method="handleCleanScriptCommand:"/></responds-to>
</class>
```

要点：

- 可用于验证打开结果：`name`（只读）、`file`（只读，文件的磁盘位置）、`modified`（只读）、`id`（只读，文档唯一标识）。
- 可写样式属性：背景色/前景色、粗线宽、键间距、标题字体与字号、链角、固定键长、线宽、标签字体与字号、放大率、页边距等。
- 包含元素：`imported picture`、`atom`、`bond`、`arrow`、`curve`、`caption`、`object`、`molecule`。
- 响应 `close` / `print` / `save` / `clean`。

## 5. `selection-object` 对象的关键属性

sdef 原文（节选 `class name="selection-object"`）：

```xml
<class name="selection-object" code="csel" description="The selection visible to the user">
    <cocoa class="CDDocumentSelection"/>
    <element type="imported picture"><cocoa key="pictures"/></element>
    <element type="atom"/>
    <element type="bond"/>
    <element type="arrow"/>
    <element type="curve"/>
    <element type="caption"/>
    <element type="object"/>
    <element type="molecule"/>
    <property name="bounds" code="pbnd" type="rectangle" description="The boundary rectangle for the selection"/>
    <property name="contents" code="pcnt" type="structure" access="r" description="The contents of the selection"/>
    <property name="Elemental Analysis" code="LMNL" type="text" access="r" description="The elemental analysis of the selected structure(s)">
        <cocoa key="elementalAnalysis"/>
    </property>
    <property name="Exact Mass" code="XMss" type="real" access="r" description="The exact mass of the selected structure(s)">
        <cocoa key="exactMass"/>
    </property>
    <property name="Molecular Formula" code="Fmla" type="text" access="r" description="The molecular formula of the selected structure(s)">
        <cocoa key="molecularFormula"/>
    </property>
    <property name="Molecular Weight" code="MlWt" type="real" access="r" description="The molecular weight of the selected structure(s)">
        <cocoa key="molecularWeight"/>
    </property>
    <property name="picture" code="PICT" type="picture" access="r" description="A picture of the selection"/>
    <property name="SMILES" code="Smls" type="text" access="r" description="The SMILES string representing the selected structure(s)"/>
    <property name="characters" code="Text" type="text" access="r" description="The text of the caption(s) in the selection"/>
    <responds-to name="clean"><cocoa method="handleCleanScriptCommand:"/></responds-to>
</class>
```

要点：

- 只读查询属性：`SMILES`、`Elemental Analysis`、`Exact Mass`、`Molecular Formula`、`Molecular Weight`、`characters`、`contents`（`structure` 剪贴板数据）、`picture`（PDF 表示的 `picture` 数据）；可写属性：`bounds`。
- 说明：以上属性依赖当前选区，本次 M2 打开/导出实验尚未验证选区行为（属于后续实验）。

## 6. `clean` 命令声明与作用

sdef 原文：

```xml
<command name="clean" code="CHMDClnS" description="Clean up the specified molecule, selection, or document">
    <direct-parameter type="specifier" optional="yes"/>
</command>
```

以及各类上的响应声明：

- `document`：`responds-to name="clean"` → `handleCleanScriptCommand:`
- `selection-object`：`responds-to name="clean"` → `handleCleanScriptCommand:`
- `molecule`：`responds-to name="clean"` → `handleCleanScriptCommand:`

要点：

- 直接参数为可选 `specifier`，可指定 molecule、selection 或 document；省略参数时的默认行为字典未明确说明（【待运行时验证】）。
- 作用（按命令描述）：对指定的 molecule / selection / document 做“clean up”（结构规整）。具体算法参数、是否改变选区或需要前台窗口，字典未提供，属于【待运行时验证】。

## 7. 其他相关命令（供参考）

| 命令 | 声明要点 |
| --- | --- |
| `close` | 直接参数 `specifier`（文档/窗口）；可选 `saving`（`yes`/`no`/`ask`）、`saving in`（`file`）。可用于仅关闭本次实验打开的文档。 |
| `quit` | 可选 `saving`（`yes`/`no`/`ask`）。本实验不应使用。 |
| `print` | file / specifier。本实验不使用。 |
| `count` / `make` | 标准 Cocoa 脚本命令。 |
| `do` | ChemDraw Suite 命令 `miscmenu`："Do the specified menu item or command"，直接参数为 `specifier`；`menu item` 与 `command` 类声明了 `do` 响应。可用于触发菜单命令，具体菜单名称需运行时探测。 |

## 8. 字典检查结论

1. 字典明确提供 `open`（file 列表 + 可选 `as`）与 `save`（specifier + `in` file + `as` 文件类型/MIME 类型），因此**在语法层面支持打开文件与另存为指定格式**。
2. 字典**没有枚举** `open ... as` 与 `save ... as` 的合法格式名称/MIME 字符串，也没有列出 Save As 弹出菜单的条目；必须运行时实验确认。
3. 已从 Info.plist 与 `ChemDrawBase` 二进制字符串找到 CDXML、MOL、SDF、PDF 的候选 UTI 与 MIME 类型（见 3.2 节），这些仅作为受控运行时实验的候选，不是字典保证。
4. `clean` 是正式暴露的命令，作用对象可为 document / selection-object / molecule。
5. `document` 的 `name`/`file`/`modified`/`id` 可用于验证文件是否真正打开，而不仅依赖 `open` 命令返回码。
