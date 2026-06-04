# CODESYS Skill

[English](./README.md)

`codesys-skill` 是一个面向 Codex 的技能，用于通过官方命令行入口和 ScriptEngine 自动化能力处理 CODESYS 3.5 与 HCPWorks3 PLC 项目。

它同时面向两类读者：

- 想把这个 skill 安装到本地 Codex 中使用的用户
- 想继续扩展脚本、参考文档和工作流的贡献者

## 它能做什么

这个 skill 的目标是让 Codex 以更安全的方式检查、评审、修改和验证 PLC 项目，并避免直接对 `.project` 文件做二进制编辑。

当前支持的工作流包括：

- 检测本机已安装的 CODESYS 或 HCPWorks3 环境
- 通过官方启动方式在 IDE 中打开项目
- 探测 ScriptEngine 是否可用以及当前环境信息
- 分析项目树和对象结构
- 提取 ST 及其他文本对象中的代码
- 构建或重建应用程序
- 收集并标准化构建诊断信息
- 基于启发式规则评审 PLC 逻辑
- 在修改前归档备份项目
- 对文本代码进行补丁修改并重新构建
- 辅助编译错误诊断与修复循环
- 扫描在线 PLC 目标并执行显式在线会话动作
- 检查库引用、设备拓扑、参数和 I/O 映射
- 对比项目并导出 PLCopenXML、原生对象、运行时文件和文档
- 在项目副本中创建 POU、GVL 和 DUT 对象

## 适用对象

如果你有下面这些需求，这个仓库会比较适合你：

- 给本地 Codex 增加一个面向 CODESYS 的专用 skill
- 自动化完成只读式项目检查
- 通过 ScriptEngine 支持受控的 PLC 代码修改
- 维护一套可复用的 CODESYS 或 HCPWorks3 项目工作流工具箱

## 安装

### 方式一：直接使用 skill 目录

把 `skill-workspace/codesys-skill` 复制到本地 Codex 的 skills 目录中。

Windows 示例目标路径：

```text
%USERPROFILE%\.codex\skills\codesys-skill
```

复制完成后，skill 目录中应至少包含：

- `SKILL.md`
- `references/`
- `scripts/`
- `agents/`

### 方式二：先克隆仓库，再复制 skill 工作区

```powershell
git clone https://github.com/chency1024dy/Codesys-Skill.git
```

然后把下面这个目录复制到 Codex 的 skills 目录中：

```text
skill-workspace/codesys-skill
```

## 使用方式

安装完成后，只要你希望 Codex 处理 CODESYS 或 HCPWorks3 项目，就可以调用这个 skill。

常见请求示例：

- “检查这个 CODESYS 项目”
- “提取这个 PLC 项目的文本代码”
- “评审这段 ST 逻辑有没有风险”
- “构建这个应用并总结编译错误”
- “修改这个 POU，另存副本后重新构建”
- “在 IDE 里打开这个 HCPWorks3 项目”
- “扫描可用 PLC 目标”
- “对比这两个项目并导出发布产物”
- “在项目副本中创建一个新的 POU”

这个 skill 的核心行为由 `SKILL.md` 约束，主要包括：

1. 先检测本机工具链和 profile
2. 优先使用官方 CLI 与 ScriptEngine API
3. 在修改前先做只读分析
4. 修改前先归档备份
5. 修改后重建并报告诊断结果

## 脚本示例

下面这些示例统一通过主机侧启动器执行，这样路径、profile、stdout 捕获以及可选 no-UI 行为都保持一致。

```powershell
$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$project = "PLCPrgDemo\RobotTest.project"
```

扫描可用 PLC 目标：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/online_scan_targets.py --stdout artifacts/online_scan.jsonl --timeout-seconds 120
```

检查库依赖和占位符：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/list_library_references.py --scriptargs $project --stdout artifacts/library_refs.jsonl --timeout-seconds 120
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/check_library_placeholders.py --scriptargs $project --stdout artifacts/library_placeholders.jsonl --timeout-seconds 120
```

导出 I/O 映射：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/export_io_mapping.py --scriptargs $project --stdout artifacts/io_mapping.jsonl --timeout-seconds 120
```

对比两个项目：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/compare_projects.py --scriptargs '"left.project" "right.project"' --stdout artifacts/project_compare.jsonl --timeout-seconds 120
```

导出发布用运行时产物：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/export_runtime_files.py --scriptargs '"PLCPrgDemo\RobotTest.project" "artifacts\runtime"' --stdout artifacts/runtime_export.jsonl --timeout-seconds 180
```

在项目副本中创建新的 POU：

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/create_pou.py --scriptargs '"PLCPrgDemo\RobotTest.project" "artifacts\RobotTest_with_pou.project" "<unnamed>/Device/Plc Logic/Application" "CODX_NewPou" "program"' --stdout artifacts/create_pou.jsonl --timeout-seconds 180
```

## 主要能力

### 1. 环境检测

主机侧辅助脚本可以识别已安装的 CODESYS 和 HCPWorks3 可执行文件，并支持带 profile 的启动方式。

相关脚本：

- `scripts/host/find_codesys_install.py`

### 2. 项目启动

这个 skill 可以通过官方启动流程在可见 IDE 中打开 `.project` 文件。

相关脚本：

- `scripts/host/open_codesys_project.py`
- `scripts/codesys/open_project_in_ide.py`

### 3. ScriptEngine 执行

主机侧启动器会通过官方 `--runscript` 入口执行 ScriptEngine 脚本。

相关脚本：

- `scripts/host/run_codesys_script.py`

### 4. 项目分析

这个 skill 可以检查项目树、枚举对象，并提取文本代码，供进一步分析或评审使用。

相关脚本：

- `scripts/codesys/analyze_project_tree.py`
- `scripts/codesys/extract_textual_code.py`

### 5. 构建与诊断

这个 skill 可以构建应用、收集消息，并把编译输出整理为更适合消费的格式。

相关脚本：

- `scripts/codesys/build_application.py`
- `scripts/codesys/collect_build_messages.py`

### 6. 代码评审

这个 skill 包含面向 PLC 逻辑和 ST 工作流的评审规则与启发式检查能力。

相关脚本：

- `scripts/codesys/review_project_code.py`

### 7. 安全修改流程

在涉及修改时，这个 skill 采用的是“先备份、再改动”的工作流，而不是直接改变项目二进制内容。

相关脚本：

- `scripts/codesys/save_project_archive.py`
- `scripts/codesys/patch_textual_code.py`
- `scripts/codesys/patch_and_rebuild.py`

## 仓库结构

```text
.
├── knowledge-base/              # 补充性的 CLI 记录和研究笔记
├── scripts/                     # 本地开发使用的主机侧和 CODESYS 自动化脚本
├── skill-workspace/
│   └── codesys-skill/
│       ├── SKILL.md             # skill 主定义
│       ├── agents/              # agent 配置
│       ├── references/          # skill 会加载的领域参考文档
│       └── scripts/             # 随 skill 一起分发的脚本
└── tests/                       # 主机侧测试
```

可以把它简单理解为：

- `skill-workspace/codesys-skill/` 是可安装的 skill 主体
- 顶层 `scripts/` 和 `tests/` 用于本地开发和验证
- `references/` 记录官方 CLI 行为、脚本边界、编辑流程和排障说明

## 开发说明

如果你想扩展这个 skill，最值得优先阅读的是：

- `skill-workspace/codesys-skill/SKILL.md`
- `skill-workspace/codesys-skill/references/`
- `skill-workspace/codesys-skill/scripts/`
- `tests/test_host_scripts.py`

当你新增一个工作流时，建议同步维护以下内容：

- `SKILL.md`
- `skill-workspace/codesys-skill/scripts/` 中打包分发的脚本
- 顶层对应的开发脚本
- 测试
- 若行为或安全边界有变化，则同步更新参考文档

## 测试

当前主机侧测试可以通过下面的命令运行：

```powershell
python -m unittest tests.test_host_scripts tests.test_codesys_workflows
```

## 安全说明与限制

- 不要直接对 `.project` 文件做二进制编辑。
- 优先使用官方 CODESYS CLI 选项和 ScriptEngine API。
- PLCopenXML 可以作为辅助格式，但并非完全无损。
- 在依赖特定版本 API 前，先探测其支持情况。
- 在补丁修改或重建前，先归档项目。
- 某些工作流依赖本机 Windows 上实际安装的 CODESYS 或 HCPWorks3。
- IDE 启动、profile 处理、提权行为以及 no-UI 表现可能随安装方式和版本不同而变化。

## 参考文档

当前打包的关键参考文档包括：

- `references/official-cli.md`
- `references/official-scripting.md`
- `references/project-analysis.md`
- `references/code-review.md`
- `references/compile-error-fixing.md`
- `references/editing-workflows.md`
- `references/troubleshooting.md`
- `references/hcpworks3-adapter.md`
- `references/version-compatibility.md`

## 状态说明

当前版本标识：`beta1.0`。

`beta1.0` 包含扩展后的 CODESYS 自动化工作流：在线发现、库与设备检查、项目导入/导出、任务与权限元数据、发布产物导出，以及基于项目副本的 IEC 对象生成。

验证状态：

- packaged skill 校验输出 `Skill is valid!`
- 回归测试通过 `tests.test_host_scripts` 和 `tests.test_codesys_workflows`
- packaged scripts 已与顶层验证过的脚本同步
- HCPWorks3 ScriptEngine 验证产物已记录在 `knowledge-base/validation/plcprgdemo.md`

这个仓库仍在持续演进中。README 描述的是当前仓库里已经提交的行为，但运行时最可靠的事实来源仍然是：

- `skill-workspace/codesys-skill/SKILL.md`
