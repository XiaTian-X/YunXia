# Agent 工作入口

本仓库开发允夏协议管理工具和 `yunxia` Skill。协议正文、审阅、registry 和发布事实由独立协议仓库维护；`yunxia` Skill 只负责具体项目采用。

## 按任务读取

从[任务导航](docs/README.md)选择工具开发、协议维护或项目采用，先确认目标仓库和当前改动。协议任务再核对协议 ID，显式读取目标仓库的 `AGENTS.md`、工具链锁、系列原则和相关设计、审阅材料，按 [固定工具链准备](docs/development.md#toolchain) 核对实际执行版本，再读取该版本的维护流程。改变工作目录不代表已加载该仓库指令，也不代表父仓当前工具就是协议锁定版本。

协议仓库默认放在 `repositories/YunXia-Agreements/`，该目录由父仓忽略。先核对独立 Git 根和远端；子仓缺失时不能向上使用父仓。工具修改提交到本仓库，协议修改提交到目标协议仓库。

## 按需采用 规夏 GuīXià（1.x）

仅适用于 [允夏 YǔnXià](https://github.com/XiaTian-X/YunXia) 主仓。只取命中项。无关业务代码、仅查命令、按固定输入离线重建或生成均不取清单和正文。配套仓、模板仓、实际项目和 Skill 使用方各自决定，不自动继承。

- 编写、修改、审查根 `README.md` 或改动影响该页的生成源 → `docs/project-readme.md`。完整审查按内容叠加名称、署名等主题，不因提及版本号或 Skill 扩围。
- 展示名、图标替代文本、About 或跨仓称谓 → `docs/project-naming.md`，同提交取 `registry/projects.toml`（清单外），按 `projects.yunxia` 和仓库地址核对身份与相关条目。
- 个人公开署名 → `docs/personal-attribution.md`。检查整段的每处署名，含格式标记外的空白，区分现行说明与保留原文。
- 制定、分配或审查发布号 → `docs/project-versioning.md`。工具与随包 Skill 共用语义版本，协议按 ID 独立使用日期版本，仍遵循目标仓锁定流程。
- 维护 Skill 规则、资源、交接或同步 → `docs/skill-maintenance.md`。
- 变更规划、风险分档或交付验收 → `docs/development-workflow.md`。编写或核对普通、高风险变更单时再取 `docs/templates/change-brief.md`，已有等价记录可复用。
- 分工、交接、整合或独立复审 → `docs/agent-collaboration.md`。单人连续处理无需拆分会话。
- 准备、审查或执行 Git 提交、推送，或核对远端交付 → `docs/git-workflow.md`。仅查历史不触发。
- 通用文档约定与审查汇总 → `docs/project-standard.md`。调整接入 → `docs/adoption.md`。

首次命中时按以下步骤读取。仅清单地址含 `main/latest/`，先从本文件逐字取用完整 URL，不自行拼清单路径。

1. 整个任务只读一次 `https://raw.githubusercontent.com/XiaTian-X/GuiXia/main/latest/manifest.json`。
2. 清单为非空 JSON 对象，仅含四字段，各层键不重复。`version` 只接受主版本 1、无前导零的三段十进制正式号，`released_at` 为不晚于北京时间今天的有效日期 `YYYY-MM-DD`，`source_commit` 为 40 位小写十六进制，`files` 按原路径列 64 位小写十六进制 SHA-256。
3. 由 `https://raw.githubusercontent.com/XiaTian-X/GuiXia/{source_commit}/{原路径}` 读取命中项，规范与模板逐份校验原始字节后再用。扩围或交接时复用同一清单和提交，每个路径（含登记）只取一次。记录版本、完整提交及校验结果。

清单或材料不可用、字段无效、缺项、越界或摘要不符时，相关符合性记「待确认」，越界提示评估迁移。不得改读开发稿、自选旧版或混用来源。仅在维护者已确认固定回退提交时才可整次重核并说明原因，当前未设回退。

本仓完整许可声明的位置按 README 规范判定。[许可摘要的默认布局](docs/maintenance.md#readme-license)仅用于目标项目未规定的部分。保留固定原文和专用流程，规则冲突时列明依据并暂停相关改动。

## 执行约定

- 工具开发按[改动与验收](docs/development.md#changes)明确目标、不变项和必验证据。协议只有初步目标时，按维护流程梳理立项、起草和审阅，不要求用户先提供完整正文。复用已确认事实和授权，只补问实质缺口，继续不依赖答案的工作。
- 区分分析建议、真实决定和待核事实。检查、审阅、工具安装或提交推送不自动构成正式发布授权；已有明确授权范围内的步骤持续完成，不反复请求确认。
- 用现有 CLI 读取状态、执行操作和核验；固定正文、版本引用及历史来源保持不变，不靠改摘要、删记录或覆盖标签绕过检查。续接任务先核对实际状态，见 [继续维护](docs/maintenance.md#resume)。
- 不创建备份用途的全仓副本、压缩包、Git bundle 或长期安装副本。保留操作所需的事务记录和失败现场；按[清理与归档](docs/development.md#cleanup)处理临时产物，不将协议工作仓库当缓存删除。
- 规则只在对应文档维护；本文件不复制命令手册，不把协议维护职责加入项目采用 Skill。

## 检查与交付

按[检查入口](docs/development.md#checks)分别检查工具和协议仓库。文档核对链接与锚点；代码或数据契约改动运行相关测试及 `make check`；构建输入改变时验证独立包。

按 [Git 阶段约定](docs/maintenance.md#git)处理已授权的提交和推送。保留其他未提交工作，排除密钥、私有证据和临时产物。分别报告验收、提交、推送、回读和发布结果，列明未决事项。
