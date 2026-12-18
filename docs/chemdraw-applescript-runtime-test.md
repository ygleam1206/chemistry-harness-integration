# ChemDraw macOS AppleScript 运行时验证报告（M1）

- 实验日期：2026-12-16
- 实验脚本：`tests/experiments/test_chemdraw_applescript.py`
- 实验性质：最小运行时验证，仅读取版本号；未开发 Adapter / MCP Server / 公共 tools 接口

## 1. 实验目的

验证当前 macOS 环境能否通过 AppleScript（`osascript`）与 ChemDraw 建立有效通信，并真实读取 ChemDraw 应用版本。此前 `docs/chemdraw-capability-assessment.md` 中的 AppleScript 结论仅来自 Info.plist 与 `ChemDraw.sdef` 的静态检查，本次实验用于补充运行时事实。

## 2. 实验环境

| 项目 | 值 | 来源 |
| --- | --- | --- |
| 项目根目录 | `/Users/grace/Desktop/chemistry-harness-integration` | Step 1 命令行确认（`pwd`） |
| 已有内容 | `README.md`、`adapters/`、`docs/`（含 `chemdraw-capability-assessment.md`）、`tests/`、`tools/`、`workflows/`、`workspace/` | Step 1 `ls` / `find`，未覆盖或删除任何已有内容 |
| 操作系统 | macOS 26.6.2（arm64） | 上一轮调研已确认；本次未重复采集 |
| ChemDraw 路径 | `/Applications/ChemDraw 22.0.0.app` | 实验脚本常量 |
| Bundle ID | `com.perkinelmer.ChemDraw.22` | 本次实验由 Info.plist 读取 |
| Info.plist 版本 | `CFBundleVersion = 22`，`CFBundleShortVersionString = 22.0.0.22` | 本次实验由 Info.plist 读取 |
| 实验时 ChemDraw 运行状态 | **已在运行**，PID 54433，启动时间为 2026-12-16 19:27:16（早于本次实验） | 本次实验 `pgrep` + `ps` 只读检查 |
| Python | `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`（3.14.0） | Step 1（默认 `python3`） |
| 依赖 | 仅 Python 标准库（`os`, `plistlib`, `re`, `subprocess`, `sys`, `time`, `dataclasses`, `pathlib`, `typing`） | 脚本实现 |

## 3. 实验使用的 AppleScript

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    get version
end tell
```

调用方式：Python `subprocess.run(["osascript", "-e", source], capture_output=True, text=True, timeout=30)`。

## 4. 实际执行结果

执行命令：

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 tests/experiments/test_chemdraw_applescript.py
```

脚本实际输出（节选，未修改）：

```text
工作目录: /Users/grace/Desktop/chemistry-harness-integration

============================================================
Step 2: ChemDraw 静态环境检查
============================================================
应用路径: /Applications/ChemDraw 22.0.0.app
应用是否存在: True
Info.plist 可读: True
Bundle ID: com.perkinelmer.ChemDraw.22
CFBundleVersion: 22
CFBundleShortVersionString: 22.0.0.22
ChemDraw 正在运行: True (PIDs=[54433])

============================================================
Step 3: AppleScript 运行时验证
============================================================
执行的 AppleScript:
  | tell application id "com.perkinelmer.ChemDraw.22"
  |     get version
  | end tell
完整命令: ['osascript', '-e', 'tell application id "com.perkinelmer.ChemDraw.22"\n    get version\nend tell\n']
returncode: 0
耗时: 0.092 秒
timed_out: False
stdout: '22.0.0.22\n'
stderr: ''

============================================================
实验结果
============================================================
结果: 成功读取 ChemDraw 版本
返回版本号: 22.0.0.22
SCRIPT_EXIT=0
```

## 5. stdout、stderr、returncode 与耗时

| 项目 | 实测值 |
| --- | --- |
| stdout | `'22.0.0.22\n'` |
| stderr | `''`（空字符串） |
| returncode | `0` |
| 耗时 | `0.092 秒`（脚本内 `time.perf_counter()` 测量，包含 `osascript` 进程启动与 AppleEvent 往返） |
| timed_out | `False`（30 秒超时未触发） |
| 异常 | 无（无 `TimeoutExpired`、无 `OSError`） |
| 是否出现权限弹窗/授权错误 | 本次命令执行期间未返回任何权限错误（stderr 为空）；是否曾在本机更早时间人工确认过自动化授权无法从本次输出判定 |
| 是否出现 Gatekeeper / 激活阻碍 | 本次调用中未出现（ChemDraw 在实验开始前已于 19:27:16 处于运行状态） |

## 6. 是否成功读取版本

**是。** 判定依据不只是 `returncode == 0`，还检查了：
- stdout 非空；
- 输出 `22.0.0.22` 匹配点分数字版本号格式；
- 主版本以 `22` 开头；
- 与 Info.plist 的 `CFBundleShortVersionString`（`22.0.0.22`）一致。

结论：AppleScript 返回版本 `22.0.0.22`，与静态元数据一致。

## 7. 遇到的问题及其可能原因

本次最小实验未遇到失败，但有以下需要在后续实验中留意的观察（均为**尚未验证的推测/待实验项**）：

1. **ChemDraw 在实验开始前已处于运行状态**
   - 事实：Step 2 检测到 PID 54433，`ps` 显示启动于 19:27:16，早于实验执行时间。
   - 影响：本次 0.092 秒的快速响应证明的是“应用已运行时”的通信能力；**冷启动**（由 AppleEvent 拉起应用）的耗时、是否触发 Gatekeeper/隔离属性拦截、是否弹出激活/授权对话框均**尚未验证**。
   - 可能原因（推测）：应用此前已由用户或先前操作启动。

2. **TCC 自动化授权状态未知**
   - 事实：本次调用未返回 `-1743` / `Not authorized to send Apple events` 等错误，stderr 为空。
   - 推测：当前执行上下文的 Apple Events 权限已放行（可能此前已授权，或无需弹窗）。具体授权条目状态需在用户确认后另行只读检查，本次未修改任何安全设置。

3. **应用未签名 + quarantine 属性的风险**
   - 事实：上一轮调研已确认应用未签名且带 `com.apple.quarantine`。
   - 本次未尝试绕过任何 Gatekeeper 机制；后续冷启动实验若被系统阻止，应记录并停止，不得绕过。

4. **sdef 与 `osascript` 工具差异**
   - 事实：本机 `sdef` 命令因未安装完整 Xcode 不可用；但 `osascript` 自带 AppleScript 组件可正常工作。字典文件读取仍以直接解析 bundle 内 `ChemDraw.sdef` 为准。

## 8. 当前可以得出的结论

### 已经通过实验验证的事实

1. 项目根目录与预期一致，实验过程未破坏既有文件。
2. Python 标准库能够读取 ChemDraw `Info.plist`，得到 Bundle ID `com.perkinelmer.ChemDraw.22` 与版本 `22.0.0.22`。
3. 本机 `osascript` 与 ChemDraw 之间的 AppleEvent 通信**运行时可用**：`get version` 返回 `22.0.0.22`，returncode 0，stderr 为空，耗时约 92 ms。
4. 实验时 ChemDraw 进程已在运行（PID 54433，启动于 19:27:16）。
5. 本次调用没有触发 macOS 自动化权限错误或 Gatekeeper 错误。

### 仍然只是推测、尚未验证的内容

1. ChemDraw 未运行时，AppleScript 能否直接拉起应用并成功返回版本（冷启动路径）。
2. 冷启动是否会触发 Gatekeeper、应用激活/许可对话框或 macOS 自动化授权弹窗。
3. 首次授权弹窗的表现与用户需如何确认。
4. ChemDraw 当前授权等级（Prime / Professional / Viewer / 未激活）——未启动界面查看。
5. AppleScript 能否执行 `open`、`save ... as`、`clean`、`do` 以及读取 `selection` 属性等更复杂操作，以及这些操作的耗时与稳定性。
6. AppleScript 返回的版本号语义（应用版本字符串）与导出格式字符串之间的映射关系。

## 9. 下一步建议

1. **先向用户确认后再做冷启动实验**：在确认 ChemDraw 已退出的前提下，重新运行本脚本，记录冷启动耗时、是否出现 Gatekeeper/权限/激活弹窗；如出现任何人工确认窗口，暂停并告知用户，不绕过。
2. **文档打开实验**：用 AppleScript `open`（以及对 `open -a` 的对比）打开 `workspace/input` 中的测试 `cdxml` 副本，验证 `name of every document` / `file of document 1`。
3. **导出与格式字符串探测**：验证 `save document 1 in POSIX file "..." as "<类型>"` 对 CDXML / MDL Molfile / MDL SDfile / SMILES 的实际效果，并确认确切类型字符串。
4. **能力读取实验**：验证 `selection` 的 `SMILES`、`Molecular Weight`、`Molecular Formula`、`Exact Mass`、`picture` 与 `clean` 命令。
5. **封装边界**：在实验结论稳定前，不将 AppleScript 写入公共 `tools/` 接口，不创建空适配器或 MCP Server；待更多能力验证通过后，再在 `adapters/` 下以统一接口封装。
