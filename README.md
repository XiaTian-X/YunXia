<p align="center">
  <img src="https://raw.githubusercontent.com/XiaTian-X/xia-logo/main/yunxia/latest/yunxia-primary-latest.svg" alt="允夏 YǔnXià" width="360">
</p>

<h1 align="center">允夏 YǔnXià</h1>

<p align="center">
  <strong>管理协议全周期，通过 Skill 帮助具体项目采用确切协议。</strong>
</p>

<p align="center">
  <a href="#当前状态">当前状态</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#项目能力">项目能力</a> ·
  <a href="#目录结构">目录结构</a> ·
  <a href="#文档导航">文档导航</a> ·
  <a href="#仓库许可与声明">仓库许可与声明</a>
</p>

---

允夏（拼音：yǔn xià）提供协议从立项、起草、审阅到发布、更新和停止维护的管理工具，并通过 **yunxia Skill** 帮助具体项目采用指定协议及确切版本。

本仓库开发工具、数据契约、适配器和 Skill。正文、审阅、版本登记及发布事实由独立的 [允夏系列协议 YǔnXià Agreements](https://github.com/XiaTian-X/YunXia-Agreements) 仓库维护。两个仓库分别提交和推送，各自保留变更历史。

| 你的目标 | 从这里开始 |
| --- | --- |
| 阅读协议正文、设计和历史草案 | [协议仓库首页](https://github.com/XiaTian-X/YunXia-Agreements#当前协议) |
| 让 Agent 立项、修改、审阅或发布协议 | [协议维护流程](docs/maintenance.md)，先核对目标仓库的固定工具链 |
| 为具体项目采用指定协议 | [查看可用版本](#快速开始) · [构建并安装 yunxia Skill](docs/development.md#安装与恢复) · [项目采用工作流](skills/yunxia/references/workflow.md) |
| 开发工具或新增适配支持 | [开发指南](docs/development.md) |

## 当前状态

| 项目 | 状态 |
| --- | --- |
| 维护工具与 Skill | `0.10.0` 开发版，尚未发布 |
| 协议仓库默认位置 | `repositories/YunXia-Agreements/`，父仓整体忽略 |
| 构建协议来源 | [sources.lock.json](sources.lock.json) 固定仓库与完整目录提交 |
| 可采用的《允夏宽松许可证》正式版 | [2026.11.29](https://github.com/XiaTian-X/YunXia-Agreements/releases/tag/yunxia-license/v2026.11.29)、[2026.12.12](https://github.com/XiaTian-X/YunXia-Agreements/releases/tag/yunxia-license/v2026.12.12) |
| 可采用的《允夏品牌标识展示许可证》正式版 | [2026.11.30](https://github.com/XiaTian-X/YunXia-Agreements/releases/tag/yunxia-brand-mark-display-license/v2026.11.30)、[2026.12.12](https://github.com/XiaTian-X/YunXia-Agreements/releases/tag/yunxia-brand-mark-display-license/v2026.12.12) |
| 本版离线目录 | 4 份正式版、4 份草案和 4 份候选。运行 `project catalog` 查看每个版本支持的操作 |
| 协议最新工作状态 | 在 [协议仓库](https://github.com/XiaTian-X/YunXia-Agreements) 查看，与本构建快照分别维护 |
| 项目采用状态 | 格式 3，使用协议 ID、版本、SHA-256 三字段引用 |
| 运行环境 | Python 3.11+；写入与恢复需要支持 POSIX 文件锁的系统 |

协议仓库的 registry 是固定版本与发布事实的唯一维护位置。历史正文从确切 Git 对象读取，迁移保留旧引用所需的固定历史来源分支，不在当前工作树复制历版正文。工具更新不会改变项目已采用的协议。

## 快速开始

**先查看可采用的协议。** 在工具仓库根目录运行，准备 Python 3.11+（含 venv 和 pip）和 Git。创建环境和获取来源时，确保仓库根目录、`.venv/` 和 `repositories/` 可写。已有可用的 `.venv` 时跳过第一行。

`source fetch` 需要访问 GitHub，并使用 POSIX 文件锁（如 macOS 或 Linux）。首次运行会在 `repositories/YunXia-Agreements/` 创建独立仓库，检出远端默认分支。已有仓库会获取对象、远端跟踪分支和标签，浅克隆还会补全历史。当前分支与未提交修改会保留。请保留这个协议工作区。若已取得并核验固定来源，可直接离线运行最后一行。

```bash
python3 -m venv .venv
.venv/bin/python -B tooling/yunxia.py source fetch --id YunXia-Agreements
.venv/bin/python -B tooling/yunxia.py project catalog
```

在输出的 `versions` 中查看协议 ID、版本、状态和 `capabilities` 支持的操作。例如，查找 `yunxia-license` 的 `2026.12.12` 正式版。目录取自 [来源锁](sources.lock.json) 指定的提交，可能与工作树或已安装 Skill 不同。获取来源不会改锁或自动切换项目已采用的协议。

**开发工具或维护协议。** 工具开发者可按[环境与检查](docs/development.md#环境与检查)准备 Make 和测试依赖，再运行 `make check`。维护协议前，按[固定工具链准备](docs/development.md#toolchain)取得目标协议仓库指定的工具提交，再读取该提交的维护指南。测试当前源码不会升级协议仓库的工具链。

**在 Codex 中使用 Skill（可选）。** 先完成上面的环境和来源准备。以下操作需要 Make、支持 POSIX 文件锁的系统（如 macOS 或 Linux）及相应目录的写权限。只想查看构建包时，运行 `make build` 即可生成或更新 `dist/skills/yunxia/`。

`make skill-install` 会构建并安装到 `$CODEX_HOME/skills/yunxia/`，未设置 `CODEX_HOME` 时使用 `~/.codex/skills/yunxia/`。**已有安装会被替换，本地修改不会合并。** 请先保存需要保留的改动。成功后工具会清理暂存的旧目录，失败时按[安装与恢复](docs/development.md#安装与恢复)处理。

```bash
make skill-install
```

安装后，在目标项目的 Codex 会话中指定许可版本和拟授权范围。可以先让 Skill 列出范围和待确认事项。

> 使用 `$yunxia` 检查当前项目。我想为有权授权的原创代码采用《允夏宽松许可证》正式版 `2026.12.12`，先按固定版本准备。请列出适用范围、应保留的已有许可和需要我确认的事项。

已有采用记录时，可以先只读比较版本。

> 使用 `$yunxia` 检查当前项目的许可更新。按采用单元比较已采用版本与离线目录中的后续正式版，列出原声明允许的选择和仍需确认的事项，暂不更改文件。

`project --root <项目绝对路径> updates` 默认只检查 `main` 单元。检查其他单元时，在 `updates` 前加 `--unit <单元名>`。结果只反映当前离线目录快照。核对原声明和变更范围后，再明确选择确切版本并预览生成物。

选择协议、生成草稿和确认采用分别记录。协议维护按 [完整流程](docs/maintenance.md) 进行，不由项目采用 Skill 创建或发布协议。

## 项目能力

### 协议全周期维护

Agent 可以从初步目标开始梳理立项、比较已有协议、起草条款和典型场景，依据实际决定修改并审阅材料。工具将审阅绑定到确切文件集合，形成固定候选，再按发布决定完成本地交付或 GitHub Release、附件核验和回执同步。

采用日期版本的仓库可以用 `agreement fix-draft` 留存可引用的普通草案。工具自动生成并校验北京时间版本号，同日的草案和候选分别编号。[日期版本与草案快照](docs/maintenance.md#calendar-versions)

正式发布完成后，工具会把该协议最新正式版的完整文件复制到协议仓库的 `agreements/<协议ID>/latest/`，供接收者直接取用。首次正式发布前没有该目录。

版本更新从明确基线开始；推荐、暂停、停止维护和撤回分别保存决定，旧固定版本仍可定位。发布中断根据已有结果恢复，不删除已公开事实伪装回滚。检查、提交、工具安装和发布是不同阶段，Agent 在已有授权范围内持续完成，不反复确认已决定的事项。

从 [Agent 工作入口](AGENTS.md) 和 [任务导航](docs/README.md) 开始；协议实质原则和专属材料随协议仓库维护，通用操作流程只在本仓库保存。

### 具体项目采用

`yunxia` Skill 在目标项目中扫描内容和已有许可，复用已确认事实并补问缺口。选定确切版本后，Skill 按原字节提供协议正文，生成范围声明及必要配套材料，最后增量核验实际目录或 ZIP 交付物。

同一项目可以按代码、文档和标识等范围建立不同采用单元。宽松许可使用 `scope-license-v1` 生成范围声明。品牌标识使用 `brand-mark-v1`，逐项核对图样、素材版本、所指对象及获准用途。软件的授权范围与标识的身份用途分别确认。[品牌标识采用说明](skills/yunxia/references/brand-mark.md)

已有有效授权未明示跟随时，继续按固定版本办理。两份 `2026.12.12` 正式版都允许许可人就具体范围明示开放后续版本选择。接收者可保留基准版，也可完整选用同一协议下符合条件的后续正式版。旧项目增加选择须另有相应授权。

Node 和 Python 项目可离线读取 npm、pnpm、Yarn、uv、Poetry 以及标准 pylock 锁文件，核对锁定包和依赖关系。已有 pip 安装报告或 SwiftPM 包依赖树的项目，也可直接导入原生 JSON。Rust、Swift 和 Gradle 项目也可直接扫描受支持的锁文件。核对特定 Android 发布变体时，可在项目现有构建环境导出其运行时依赖图。Skill 也能导入 Cargo metadata、CycloneDX 或 SPDX JSON。日常开发只需 Python 即可核对五个生态的固定样例。[依赖核对示例](skills/yunxia/references/workflow.md#dependency-evidence) · [样例与 CI](docs/development.md#ecosystem-ci)

安装后的 Skill 携带固定目录和资产，无需网络、Git 或两个源码仓库。结构检查核对材料和记录的一致性。权属和许可兼容性仍需依据实际情况判断，署名、Git 身份或模型调用记录不能单独证明权属。

## 目录结构

```text
.
├── AGENTS.md
├── sources.lock.json            # 固定协议来源
├── tooling/                     # 管理、适配和构建引擎
│   ├── src/yunxia/
│   ├── schemas/
│   └── tests/
├── skills/yunxia/               # 项目采用 Skill 指令
├── docs/                        # 通用流程、架构和开发说明
├── repositories/                # 父仓忽略的独立协议仓库
│   └── YunXia-Agreements/
└── dist/                        # 忽略的构建与检查产物
```

协议仓库包含 `agreements/`、`registry/`、来源迁移清单和系列原则，以 `toolchain.lock.json` 固定维护工具提交。仓库身份、来源锁、历史取材和分发边界见 [架构说明](docs/architecture.md)。两个仓库可分别克隆；构建前必须具备来源锁所需的完整对象，缺失时明确失败，不回退到当前正文。

## 文档导航

| 阅读目的 | 文档 |
| --- | --- |
| 让 Agent 参与维护或选择任务 | [AGENTS.md](AGENTS.md) · [任务导航](docs/README.md) |
| 理解两个仓库和固定来源 | [架构与固定来源](docs/architecture.md) |
| 立项、修改、审阅和发布协议 | [协议全周期维护](docs/maintenance.md) |
| 提交推送或继续已有任务 | [Git 阶段约定](docs/maintenance.md#git) · [继续维护](docs/maintenance.md#resume) |
| 开发、更新来源、构建和安装 | [开发指南](docs/development.md) |
| 从独立协议仓库启动固定版本工具 | [固定工具链准备](docs/development.md#toolchain) |
| 阅读具体协议和系列原则 | [协议仓库](https://github.com/XiaTian-X/YunXia-Agreements) |
| 通过 Agent 适配具体项目 | [Skill 入口](skills/yunxia/SKILL.md) · [项目工作流](skills/yunxia/references/workflow.md) |
| 为标识核对图样和身份用途 | [品牌标识采用说明](skills/yunxia/references/brand-mark.md) |
| 恢复项目未完成事务 | [事务恢复](skills/yunxia/references/recovery.md) |
| 查看工具变化 | [变更记录](CHANGELOG.md) |

## 仓库许可与声明

本仓的工具代码、适配器、Skill 指令、文档、测试和配置中，夏 Xià 有权授权的原创部分已采用《允夏宽松许可证》。基准版和本次交付选用的版本均为 `2026.12.12`。[许可证全文](LICENSE.md) · [逐文件授权范围与选版声明](PROJECT-RIGHTS.md)

| 许可人 | 公开署名 | 采用日期 |
| --- | --- | --- |
| 夏 Xià（个人） | 夏 Xià | `2026-12-13` |

**明示跟随后续版本。** 在上述授权范围内，接收者可完整选用基准版或同一协议 ID（`yunxia-license`）的任一后续正式版。选版不扩大授权范围。[此前按 `2026.11.29` 作出的授权](https://github.com/XiaTian-X/YunXia/blob/3dfde993737b50b722dd9403ce67ff9c810f8ec8/PROJECT-RIGHTS.md)继续有效。

- **源码交付**　交付需要依赖本许可的材料时，按第 5 节提供适用的权利声明、署名、许可证名称、确切版本和全文。根目录的许可全文及随附声明可随所选材料原样复制、转交。[第三方与保留声明](THIRD-PARTY.md)
- **制作与来源**　项目由 夏 Xià 提出想法，使用 OpenAI 的 AI 工具实现。独立协议仓的内容、历史材料、外部依赖及品牌标识各有其权利依据。[AI 使用说明](AI-USAGE.md) · [来源与例外](docs/project-rights.md)
- **离线 Skill** 夏 Xià 有权处分的目录材料可以随官方离线 Skill 包原样复制、分发，并保留原有声明与例外。[离线 Skill 的随包声明](skills/yunxia/NOTICES.md)
