# 协议全周期维护

本指南是通用维护流程。协议仓库保存当前工作材料、registry、审阅与发布事实；工具仓库提供操作能力。先读目标协议仓库的 `AGENTS.md` 和系列原则，并按 [架构说明](architecture.md) 确认两个独立 Git 根。

先按 [固定工具链准备](development.md#toolchain) 核对协议仓库指定的工具提交和工作区。下列命令从已选定的工具仓库根执行；若工具位于协议仓库的 `.yunxia-tool/`，把协议路径替换为实际协议根的绝对路径，不沿用默认嵌套路径。从其他工作目录执行时使用工具入口的绝对路径。`--repository` 必须指向协议仓库，不能指向父工具仓库或尚未初始化的子目录。

```bash
yunxia_protocol="repositories/YunXia-Agreements"
git -C "$yunxia_protocol" rev-parse --show-toplevel
python3 -B tooling/yunxia.py check --repository "$yunxia_protocol"
```

目标仓库的 `agreements/` 保存工作资料，`registry/<协议ID>/<版本>.json` 登记固定版本及发布事实，历史正文从完整 Git 提交和真实路径提取。标签指向源码提交，登记和发布回执可以在后续提交保存。工具不自动替用户提交或推送，Agent 按 [Git 阶段约定](#git) 完成已授权操作。

从 [任务导航](README.md) 选择章节。示例中的协议 ID、版本、路径和发布决定需替换为实际值；已有协议先运行 `agreement --repository "$yunxia_protocol" inspect --id <协议ID>` 查看工作信息和固定版本。命令本身及输入字段以已选定工具的帮助和检查结果为准。

<a id="create"></a>

## 设立与起草

用户可以只提出目标，不必先准备完整正文。Agent 先读取已有协议及相关设计，整理适用对象、拟解决的问题、希望允许和限制的行为，以及与现有协议的关系；判断应新增协议、修改现有工作稿，还是从固定版本发起修订。

把已有事实、用户决定、Agent 建议和待核事项分开。只集中补问会改变条款或采用范围的关键缺口，每轮通常不超过三组；提供已找到的依据和可选取舍，未知信息保留待核，不猜测主体、权限或兼容结论。用户已明确的决定直接复用，等待答案时继续独立可完成的研究和资料整理。

目标与关键取舍足以起草后，由 Agent 编写初始正文，使用真实临时输入文件调用 `create`。稳定 ID、显示名称、设立目的和目标版本应明确；仅换名不能冒充新的协议效果。初稿建立后，把设计理由写入 `design.md`，问题和未决事项写入 `review.md`，不再另建一套任务状态库。

**选择协议仓库。** 在现有协议仓库新增第二份或后续协议时，沿用仓库身份和锁定工具，为新协议选择未占用的 ID，直接进入下方的草案步骤。

如果需要另建独立协议仓库，先选定可信的工具仓库地址和确切提交。在该工具工作区用 `git remote get-url origin`、`git rev-parse HEAD` 和 `git status --short` 核对来源、完整提交及干净的工作树。将 `yunxia_protocol` 设为新协议仓库的绝对路径，执行 `git init "$yunxia_protocol"`。在新仓根目录建立 `toolchain.lock.json`，按以下结构填写刚核对的实际值：

```json
{
  "format_version": 1,
  "repository": "<已确认的工具仓库地址>",
  "commit": "<已选定的完整工具提交>"
}
```

从与锁文件一致的工具工作区执行 `python3 -B tooling/yunxia.py repository init --repository "$yunxia_protocol" --id example-repository`，将示例 ID 换为实际仓库 ID。建立根 `README.md` 的“当前协议”清单、`AGENTS.md`、`docs/README.md` 维护导航和 `docs/principles.md` 系列原则，导航链接到首页清单。提交新仓时一并纳入工具链锁。后续维护按[固定工具链准备](development.md#toolchain)取得并核对同一工具版本。

**建立草案。** 对采用[日期版本](#calendar-versions)的仓库，省略下面示例的 `--version 1.0.0` 或传入预定的正式日期。执行时替换为实际协议参数和初稿路径。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" create --id example-license --name 示例协议 --purpose 实际设立目的 --version 1.0.0 --text /private/initial-text.txt
```

在新建的 `agreements/<协议ID>/` 中补齐 `README.md` 的协议定位、`design.md` 的设计依据、`review.md` 的审阅问题、`adoption.md` 的人工采用路径。按实际场景添加 `cases.json` 与必要模板。模板应服务真实采用方式，不引入正文中没有的许可条件。检查正常使用、边界情形和容易误解的情形，给后续审阅提供可讨论的具体案例。日常编辑通过 Git 留痕，并行修订使用分支。

在协议仓库根 `README.md` 的“当前协议”清单新增一行，链接到新协议的 `README.md` 和工作正文，标明目标版本及草案状态。新建许可证（`kind=license`）使用 `LICENSE.md`，其他类型使用 `text.txt`。首次起草时，固定历史和正式发布均填“暂无”。维护导航引用首页清单，全部协议名称集中在首页列举。

已有许可证工作稿可继续使用 `LICENSE.txt` 或 `text.txt`。转为 Markdown 时，在当前草案目录将正文移为 `LICENSE.md`，编辑标题、段落及需保留的文内链接，并更新仓库导航、采用指南和 Git 文件属性。每份工作稿只能有一个正文文件。文件名也参与审阅快照，改名后须重新审阅才能冻结新候选。既有版本、历史正文链接和已交付的包始终按原登记读取。

**核对新增结果。** 从维护导航进入首页清单，确认既有协议仍在列，并打开新协议的介绍和工作正文。运行以下命令，核对 `inspect` 返回新 ID、目标版本、`stage=draft` 和空的 `fixed_versions`，再确认仓库检查列出全部协议且 `valid=true`：

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" inspect --id example-license
python3 -B tooling/yunxia.py check --repository "$yunxia_protocol"
```

新协议在首个候选冻结前可以没有自己的 `registry/<协议ID>/`。定位、设计和采用材料已补齐，未决项已记录，导航和命令结果核对通过后，进入[审阅与冻结](#review)。

<a id="calendar-versions"></a>

## 日期版本与草案快照

对采用日期版本规范的协议仓，先运行 `repository enable-calendar --id <仓库ID>` 并提交生成的 `repository.json`。工具会核对既有固定记录和仓库身份，再启用 `calendar-shanghai-v1`。已固定的历史版本继续按原名与摘要解析。未启用该策略的仓库继续使用各自原有的版本标识。下文其他章节的 `1.0.0` 等示例适用于自选版本的仓库。

若升级检查报告 `CALENDAR_UPGRADE_PENDING_VERSION`，按报错列出的标签和登记路径，用原编号与原输入恢复中断的操作，提交相应登记，再启用日期规则。

在日期仓使用 `create` 或 `revise` 时可省略 `--version`，把正式目标留到发布时确定；若已安排具体日期，也可传入纯日期目标。先提交待固定的协议材料，再按实际维护阶段运行对应命令。下列命令是三个独立操作的示例，普通草案无需先获审阅批准，冻结候选与正式发布仍各自要求有效决定。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" fix-draft --id example-license
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" freeze --id example-license --notes /private/release-notes.md
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" publish --id example-license --candidate "$candidate_version" --destination "$release_directory" --input /private/publication-decision.json
```

从冻结结果的 `frozen.version` 取得 `candidate_version`。省略 `--version` 时，工具按北京时间生成固定草案、候选和正式号，例如 `2026.11.22-draft.1`、`2026.11.22-rc.1`、`2026.11.24`。草案和候选序号分别递增。显式传入的版本也须通过日期、阶段及占用检查。普通草案的登记状态为 `fixed-draft`，固定它不会生成审阅批准或更新 `latest/`。用 `agreement inspect` 查看固定引用，用 `check --repository` 核对登记、标签和源文件。

发布前单独核对正文里写明的版本与候选材料。工具原样交付已审阅的正文。跨日恢复时先复用原候选、渠道和发布决定。未交付且目标日已过，保留旧意图，按新目标审阅、冻结和授权。已实际交付则沿用原号，补验后将首次交付与本次核验时间一并报告。遇到交付时间或材料不符时，先核对渠道证据，再决定如何恢复。

在同一 Git 仓库的关联工作树中恢复发布时，如果已有完成回执，工具会核对并原样复用。如果只有首次交付的时间证据，补写的回执保留原交付日，另记本次核验时间。GitHub Release 已公开而固定标签缺失时，应核实远端状态后处理。

<a id="edit"></a>

## 修改工作材料

修改前先 `inspect`，核对工作稿、固定基线、审阅是否仍有效以及未提交改动。继续当前草案可直接修改工作材料；从固定版本开始下一版时，先按 [版本修订](#revision) 执行 `revise`，不能先改正文再用该命令覆盖变化。

Agent 应说明修改原因、涉及条款、行为变化和受影响案例，再同步设计、采用指南及必要模板。仅说明或显示名称变化也可能改变审阅材料摘要，必须重新核对原审阅；正文中名称改变属于正文修改。协议 ID、旧版本和固定记录保持不变。更名的理由及原名称在当前说明中记录，不追溯重写已固定草案、候选或正式版，也不自动修改旧项目采用。

修改显示名称时，使用显式更名操作并记录实际原因：

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" rename --id example-license --name 新显示名称 --reason 实际更名理由
```

`rename` 只修改当前元数据名称并追加名称历史，清除旧批准并回到 draft；相同名称不产生新变更。它不修改正文、协议 ID、历史 registry 或标签。Agent 随后按实际任务更新当前介绍和导航，正文中的名称如需变化仍须按草案修订或新版本处理。暂停或已停止维护的协议先按真实决定恢复维护状态，再更名。

修改后给出差异和影响，核对正文与说明一致、旧引用仍可解析、未决项没有被删除或误写成确认。实际结论进入审阅流程；只要求讨论或审查的任务不扩展成修改、提交或发布。

<a id="notice-format"></a>

### 官方声明格式规范

维护者起草或更新仓库声明、采用模板和 Skill 输出时，统一使用下列字段和术语。下游可按交付载体选择版式，并按所用许可版本履行声明、署名及全文交付条件。

| 项目 | 写法 |
| --- | --- |
| 许可人 | 写对所列材料作出本次授权的个人或组织。需要说明代表关系时，另记谁代表哪一方授权。 |
| 公开署名 | 照录为相应材料明确指定的名字，保留大小写、重音、内部空格和排列顺序。允夏工具仓和协议仓的现行维护声明中，许可人和公开署名均写作「夏 Xià」，中间保留一个半角空格。其他项目按各自确认的名字填写。未指定时可省略本项目的公开署名字段，随材料已有的第三方署名仍按原声明保留。 |
| 创作与来源 | 按实际需要说明作者、贡献者、AI 参与及材料来源。个人提出想法、使用 AI 实现等制作事实本身不足以确定谁能授权。 |
| 许可名称与术语 | 首次引用时按所选版本写登记名称，例如《允夏宽松许可证》（YunXia Permissive License）。上下文明确时可用“本许可证”。“交付”“再许可”“独立实现”依所选版本的定义使用，分别说明转交副本和作出再许可的情形。 |
| 版本与日期 | 固定引用照录协议 ID、确切版本及完整正文 SHA-256。许可版本（如 `2026.11.29`）、所授权材料的版本、实际采用日期（如 `2026-11-30`）各自标明。Markdown 中可用反引号标出 ID、版本、摘要和文件路径。 |

项目采用声明应能定位授权内容、例外及对应全文。范围简单时可用短段落，多种材料适用不同条件时可按材料列表。AI 使用说明按制作事实行文。拟采用的模板保留占位符并标为“拟采用”，正式声明只记录已确认的授权。模板自身的复用声明与供采用者填写的示例分别标明。

格式调整只作用于正在编辑的声明或模板。引用历史版本时照录其当时名称和版本，保留已固定正文、历史草案及第三方声明的原文和署名。

<a id="readme-license"></a>

### README 的许可入口与摘要

为项目办理采用时，默认核对已有 README 的许可入口。更新时优先遵循项目已有的语言、标题层级、目录及排版约定。

- **已有许可章节**，在原位置更新本次采用的说明，即使章节位于文末也保留原位置。保留原有许可、第三方归属和其他材料的说明。再次运行时复用同一章节。
- **首次增加许可章节**，默认放在项目简介之后；简介之后已有“当前状态”等状态概览时，放在状态概览之后。标题沿用 README 的语言，例如“许可与声明”或“License”。已有目录或页首导航时，按其现有形式为该章节保留一个入口。
- **摘要内容**，写清哪些目录、文件或其他材料采用哪份许可证及确切版本。权限仍在核对时写“拟采用”，取得适用于所列范围的授权确认后写“已采用”。已有主许可证或部分材料使用其他许可时，保留其适用范围。写到许可人或公开署名时，照录项目已确认的字段。
- **链接和复核**，从 README 链接到接收者实际可取得的对应版本全文和范围声明。正式交付时核对实际文件名、相对路径和目录锚点。README 属于范围快照时，先定稿 README，再更新其内容摘要、重新生成范围声明并核验实际交付物。[项目采用工作流](../skills/yunxia/references/workflow.md#readme-license)

<a id="review"></a>

## 审阅与冻结

输入是当前完整材料及实际审阅决定；冻结还需要未占用的候选标识和版本说明。Agent 审阅定义与主体是否一致、条款是否冲突、许可范围及例外是否清楚、条件和后果是否衔接，以及场景、模板、采用指南是否符合正文。对版本更新还要说明相对基线的变化及旧项目可能受影响的部分。

来源引用和比较结论应有可追溯依据；无法确认的事实保持待核。需要独立复核时可委派其他 Agent，但如实记录其参与范围，不能把模型意见写成真实用户、组织或其他审阅者的决定。

审阅分析写入该协议的 `review.md`；已确认的设计取舍保存在 `design.md`。实际批准或要求修改的结论通过工具写入维护元数据。复用当前任务中真实、足够明确的委托和决定；只有批准或发布范围确实缺失时才补问，先把待决定材料整理到可审阅状态，不重复要求已给出的授权。

<a id="release-blockers"></a>

### 哪些未决事项会阻止发布

在 `review.md` 逐项写明涉及的条款或材料、谁能核实、现有依据、影响哪个阶段，以及如何确认问题已解决。沿用原记录更新处置和证据位置，历史意见保留原来的适用版本。判断依据是问题对**本次拟发布版本**的实际影响。

| 未决事项 | 对本版的处理 |
| --- | --- |
| 正文的授权对象或条件相互矛盾，拟发布的文字或附件缺少必要的分发依据，或指南作出了依据不足的兼容承诺 | 阻止批准、冻结和发布。在 `open_issues` 列明问题。有实际要求修改的决定时记录 `changes-required`。补证、修订条款或收窄承诺后，对完整材料重新审阅。 |
| 固定基线无法核验，或采用指南指向接收者无法取得的材料 | 基线须核实后才可发起修订。按[交付清单](#local-publication)核对指南，缺少所需材料时须修好再批准。冻结后才发现断链时，暂停发布，保留原候选，重新审阅和冻结修正稿。 |
| 候选来源或附件摘要无法核验，或发布决定尚未覆盖确切候选和渠道 | 可以保留已冻结候选。完成核验并取得适用决定后，才执行 `publish` 或 `--prepare`。准备后发生交付或回执故障时按[恢复流程](#recovery)核对原意图。 |
| 只有具体采用者才能提供的事实，例如其使用哪个第三方组件、具有哪些授权、以何种方式交付 | 在 `adoption.md` 说明触发条件、谁来核实及缺证时应暂停哪项采用决定。只要本版的条款和对外说明已准确限定范围，该事实可以继续待核。若本版却承诺该组件普遍兼容，这项承诺即属于第一类。 |

只有审阅者已对本版阻止批准的事项逐项给出处置依据，并实际批准当前材料，才记录 `approved` 和空的 `open_issues`。例如，指南中将“与某许可证完全兼容”改成有依据的具体适用条件后，应保留原问题和修改位置，在 `inspect` 返回的新摘要上记录决定。批准后的材料如有变化，按新摘要再审。发布前还要核对冻结时加入的版本说明是否符合审阅结论，以及冻结后发现的问题是否影响所选候选。

### 记录决定并冻结候选

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" inspect --id example-license
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" review --id example-license --input /private/review.json
```

`review.json` 的字段为 `source_sha256`（取自本次 `inspect`）、`reviewer`、`date`、`decision`、`basis` 和 `open_issues`。日期使用 `YYYY-MM-DD`，未决项使用字符串数组，决定取 `approved` 或 `changes-required`。摘要绑定正文、定位、设计、审阅分析、采用指南、存在的场景和模板，以及修订基线。批准记录自身和推荐等管理状态不参与递归摘要。工具记录实际提供的审阅决定，审阅者的权限和决定依据由维护者核实。

需要引用共享规则时，在该协议agreement.json的可选review_dependencies列表中声明仓库相对文件路径，例如docs/principles.md。依赖限于docs/或agreements/下的普通资料文件，不能指向私有路径、协议元数据或发布登记。审阅清单按格式1保存这些依赖的原始字节摘要；依赖内容或声明范围改变后须重新审阅。冻结时依赖也必须已提交，之后始终从该固定提交读取。审阅材料的增加、删除和重命名都须进入该源码提交；文件集合不一致时在创建候选标签与登记前拒绝。未声明依赖时不生成空依赖字段。

审阅后按 [Git 阶段约定](#git)核对实际材料、审阅记录及共享依赖。提交前分别核对协议仓的暂存、未暂存和未跟踪内容。

```bash
git --no-optional-locks -C "$yunxia_protocol" status --short --branch --untracked-files=all
git --no-optional-locks -C "$yunxia_protocol" -c diff.autoRefreshIndex=false diff --cached --no-ext-diff --no-textconv
git --no-optional-locks -C "$yunxia_protocol" -c diff.autoRefreshIndex=false diff --cached --check --no-ext-diff --no-textconv
git --no-optional-locks -C "$yunxia_protocol" -c diff.autoRefreshIndex=false diff --no-ext-diff --no-textconv
```

发现无关暂存项或缺少审阅材料时，保留现场，先隔离本次变更。确认范围后按授权提交，再核对父提交、实际文件树及剩余差异。仅获提交授权时到此为止。

冻结前另核审阅批准、候选范围和冻结授权。实际提交与审定材料一致后，才可执行下例。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" freeze --id example-license --version 1.0.0-rc.1 --notes /private/notes.md
```

协议可将 `agreements/<协议ID>/release-notes.md` 列入 `review_dependencies`，把随包说明纳入审阅。此时 `freeze --notes` 提供的 UTF-8 文件须与已审稿逐字节一致，包括换行。冻结与重试都会核对其摘要。首次冻结若遇到 `REVIEWED_NOTES_MISMATCH`，本次不占用候选号；可换用已审文件，或修订说明并重新审阅后冻结。

freeze核对已提交材料与当前审阅，保存源码提交、文件映射、原始字节摘要、审阅记录和版本说明，并创建本地注释标签example-license/v1.0.0-rc.1。候选固定后不能改绑源码；标签存在但指向不同提交会失败。工具不执行历史提交中的代码，不以当前工作正文替代缺失历史对象。候选号必须不同于target_version，已有版本号不能重复用于新修订。

若中断发生在候选标签已创建、registry 尚未写入之间，保持原协议、候选号、材料和说明输入，重试同一冻结操作。工具沿用现有标签的原源码提交重新核对；HEAD 因无关提交前进不会要求移动标签，审阅材料改变则拒绝恢复。登记已经存在时先核验既有候选，不覆盖或重新占用版本号。

Git保存历史字节；registry保存版本身份、审阅和发布事实。候选中的小型说明与审阅记录可由登记生成，协议正文不在登记中复制。后续构建生成包内文件清单与摘要，包清单不包含自己的摘要或未来发布回执。

registry中的审阅依据、版本说明和发布决定会进入公开登记或发布包，只填写可公开的摘要与必要定位信息；私人合同、凭证和完整内部证据另行保存。校验覆盖完整Git历史，包括合并分支及合并提交中的登记，并忽略本地grafts/replace对历史视图的替换；拒绝版本改绑、发布回执或撤回事实的删除。

完成条件：仅审阅任务交付实际结论和未决项；需要冻结时，批准仍覆盖当前材料，候选登记为 `status=candidate`，源码和标签可解析，仓库检查通过。工作元数据的 `stage` 与固定版本的 `status` 分开，不用工作阶段代替候选或发布结果。

<a id="local-publication"></a>

## 发布决定与本地交付

同一协议的每个正式版本只能登记一个发布渠道和目标。先按发布授权选定仓库外的本地目录或 [GitHub Release](#github-publication)。`publish` 一旦写入发布意图就会占用正式版本号，包括仅使用 `--prepare` 的情况。若计划在 GitHub 发布，直接走 GitHub 流程。本地演练使用临时协议仓和测试决定。同一版本完成本地交付后再改用 GitHub，或在准备后更换目标，会得到 `PUBLICATION_INTENT_CONFLICT`。

在[审阅工作稿](#release-blockers)时，从仓库中的指南和预期交付目录分别检查链接。新建许可证的交付包根目录有 `LICENSE.md`、`adoption.md`、`notes.md`、`review.json` 和发布时生成的 `manifest.json`。已按 `LICENSE.txt` 或 `text.txt` 固定的候选在交付和恢复时仍使用原名。检查 Markdown 正文中的术语链接时，也在实际包目录里核对目标章节。分别从仓库和交付目录解析相对路径，核对目标文件及章节锚点。例如 `templates/示例.md` 可以在仓库中打开，打包时却没有这个路径。可将必要内容直接写进指南，使用两处均可打开的相对链接，或链接到可读取的固定提交中的文件和章节。对于仅在交付时生成的文件，可以直接写文件名。

候选冻结后、首次执行 `publish` 前，对该候选再核对一次。按候选登记的 `source.commit` 和 `source.files["adoption.md"]`，用 `git -C "$yunxia_protocol" show "<提交>:<路径>"` 读取实际指南，对照登记的 `files` 键和正式包新增的 `manifest.json` 检查链接。发现缺件或断链时先修正工作材料、重新审阅并用新候选号冻结，保留原候选，直到通过再准备正式版本。用 `inspect` 读取所选候选在 `fixed_versions` 中的 `package_sha256`。`publication.json` 填写 `date`、`confirmed_by`、`basis` 和 `candidate_sha256`，后者使用整个候选包摘要。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" inspect --id example-license
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" publish --id example-license --candidate 1.0.0-rc.1 --version 1.0.0 --destination /outside/releases/example-license-1.0.0 --input /private/publication.json
```

正式版本必须等于候选来源中已审阅的 `target_version`。工具先登记 `prepared` 发布意图，再向选定的仓库外目录交付、逐项核对文件并登记本地完成回执。目标已有不同内容时拒绝覆盖。中断后使用相同输入重试，复用一致的交付并补齐回执。

完成回执写入后，工具自动同步[最新正式版目录](#latest-directory)。完成后运行 `agreement --repository "$yunxia_protocol" verify-publication --id example-license --version 1.0.0` 核对实际目录，确认登记为 `status=released` 且 `publication.state=published`。从该目录打开 `adoption.md`，确认上面核对的材料和锚点在接收者使用的路径上可达。工具的文件摘要核验与这项链接检查分别记录结果。

<a id="github-publication"></a>

## GitHub发布与恢复

选择 GitHub 渠道时，先完成[发布决定与候选材料核对](#local-publication)，在该正式版本首次占号时指定 `--github`。GitHub 渠道使用 github.com，需要已认证的 gh、明确的协议仓库、候选和发布决定。`OWNER/REPO` 替换为协议仓库的实际目标，并核对协议仓库 origin 指向该目标。以下命令用于已获得该渠道发布授权的任务。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" publish --id example-license --candidate 1.0.0-rc.1 --version 1.0.0 --github OWNER/REPO --input /private/publication.json --prepare
```

按[两仓 Git 阶段约定](#git)核对并提交准备记录、候选与修订基线登记及协议元数据，把已审定提交推送到获准的目标引用并回读。单独核对每个依赖标签。下例假定 `origin` 仅读写同一已核实的协议仓，且已明确授权推送该候选标签。先核实远端状态以及本地附注标签对象和源码提交，确认一致后再使用已审定的标签对象 ID。

```bash
candidate_ref=refs/tags/example-license/v1.0.0-rc.1
# candidate_oid 取自已审定的附注标签对象，不能用源码提交代替
git -C "$yunxia_protocol" push --no-follow-tags origin "${candidate_oid:?缺少已审定标签对象}:$candidate_ref" &&
  git -C "$yunxia_protocol" ls-remote --tags origin "$candidate_ref" "$candidate_ref^{}"
```

回读须同时匹配完整标签引用及其对象 ID、剥离后的源码提交。空结果或差异未查明时暂停公开。

正式标签由[发布工具](../tooling/src/yunxia/github.py)单独处理。当前实现推送正式标签时不运行本地 `pre-push` 钩子。提前核对适用的推送限制和必验项，不能用候选标签的结果代替。若要求执行该钩子且没有获准的替代方式，暂停发布。所有前置条件通过并取得发布授权后再执行下例。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" publish --id example-license --candidate 1.0.0-rc.1 --version 1.0.0 --github OWNER/REPO --input /private/publication.json
```

核对完成回执和 `agreements/<协议ID>/latest/` 副本。按授权一起提交、推送并回读，再核验远端。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" verify-publication --id example-license --version 1.0.0
```

准备阶段占用正式版本身份并固定来源、标签、发布决定和附件摘要。登记及其候选、修订基线等依赖必须在同一已提交快照中完整可读，并已推送；依赖标签也必须可从远端解析到固定提交。发布工具在任何远端写入前核对这些条件，随后核对正式版本标签、创建或恢复draft Release、核对已有附件并补齐缺失项，最后公开并下载验证，再写完成回执。工具不替维护者提交或推送任意工作树文件。

存在迁移清单时，固定的历史来源分支也必须在远端存在并指向登记提交；仅旧提交仍可读取，不能代替分支保留核验。

跨Git和GitHub的操作不能作为单次原子事务。上传超时后，使用相同输入重试，工具会先查询实际远端结果；同名同摘要附件可以复用，同名不同内容必须报冲突，不覆盖。启用不可变发布时必须在公开前上传全部附件。Release已公开但本地回执尚未写入时，使用相同发布输入核验并补写；回执已经写入但尚未提交或推送时，先核对并提交、推送更新的登记，再运行 `verify-publication`。不能删除已公开结果来伪装回滚。

GitHub 附件完成公开下载核验并写入回执后，工具自动同步[最新正式版目录](#latest-directory)。完成交付时，按标签和附件名下载实际公开的 ZIP，例如 `gh release download example-license/v1.0.0 --repo OWNER/REPO --pattern 'example-license-1.0.0.zip' --dir "$release_check_dir"`，其中 `release_check_dir` 指向本次核验的临时目录。将 ZIP 解压到空目录，从解压出的 `adoption.md` 核对采用材料和锚点。登记应为 `status=released`、`publication.state=published`，完成回执已提交并推送，且 `verify-publication` 返回远端附件和登记同步核验通过。尚未满足的条件按实际阶段报告。

`publication.state=published` 记录历史交付事实，当前远端不可用另由核验结果报告，不能把已发布版本退回未发布。Release标题、说明、latest和预发布标记不是固定内容的唯一依据。主体版本、原始正文摘要、标签目标和登记的附件集合均须匹配。

<a id="latest-directory"></a>

## 最新正式版目录

Agent 按已获授权的本地或 GitHub 流程执行正式发布。工具在成功核验交付并写入完成回执后，自动将正式包中解包后的五份文件原样写入协议仓的 `agreements/<协议ID>/latest/`。其中 `manifest.json` 标明正式版本及文件摘要。草案、候选和 `--prepare` 不生成或覆盖该目录。

“最新”按同一协议未撤回的正式发布回执的完成时间判断。重试较早的发布会重新核对当前最新记录。撤回当前版本后恢复前一个仍可分发的正式版；全部撤回时移除经核验的旧副本。若旧回执的完成时间无法区分先后，工具报告歧义，保留已有内容。

若正式发布或撤回已经登记，但复制未成功，命令以非零状态返回并保留已完成的事实。先检查报错与目录内容，处理意外文件或人工修改，然后从固定工具重试下面的命令。同步从固定来源和登记清单重建，不需要再次发布。只读 `check --repository` 可核对副本。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" sync-latest --id example-license
```

Agent 核对 `latest/` 与回执后，将该目录的新增、替换或删除连同对应登记纳入本阶段已授权的 Git 提交。是否推送依任务授权。既有项目继续使用其已确认的固定版本。

<a id="revision"></a>
<a id="更新推荐与维护状态"></a>

## 更新版本

先用 `inspect` 核对协议 ID、当前基线、目标版本与审阅状态，再用 `git -C "$yunxia_protocol" status --short --branch` 查看协议仓库的工作树。如果任务是继续当前草案，按[修改工作材料](#edit)编辑即可。发起下一版修订时，先选定已登记的基线和未占用的新目标版本。若当前正文仍与基线一致，且当前草稿和审阅可以转入新一轮修订，使用 `revise` 启动下一版。

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" revise --id example-license --base 1.0.0 --version 2.0.0
```

**从较早的固定版本另开修订。** 如果主工作树正在起草其他版本、已有待保留的改动，或 `revise` 提示 `WORKING_TEXT_DIFFERS_FROM_BASE`，保留原工作树。从包含所选基线登记的协议仓库提交建立修订分支和独立工作树。通常该提交是当前 `HEAD`。登记中的 `source.commit` 用于取材，它可能早于 registry 的建立，甚至属于拆仓前历史。

下面从工具目录执行，按实际任务替换协议 ID、基线和目标版本，并选择尚未占用的分支名及目录。如果登记位于其他维护分支，将 `worktree add` 末尾的 `HEAD` 换为该分支中已核对的目录提交。先确认起点提交中的工具链锁与当前执行工具一致。示例仅在新工作树中准备基线，固定记录和原工作树中的未提交工作均予以保留。

```bash
(
  set -eu
  yunxia_id=example-license
  yunxia_base=1.0.0
  yunxia_next=1.0.1
  yunxia_root=$(git -C "$yunxia_protocol" rev-parse --show-toplevel)
  yunxia_tree="${yunxia_root%/*}/${yunxia_id}-${yunxia_next}"
  git -C "$yunxia_root" worktree add -b "revision/$yunxia_id-$yunxia_next" "$yunxia_tree" HEAD
  python3 -B tooling/yunxia.py check --repository "$yunxia_tree"
  python3 - "$yunxia_tree" "$yunxia_id" "$yunxia_base" <<'PY'
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "tooling/src")
from yunxia.catalog import body_filename

tree, agreement, version = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
record = json.loads((tree / "registry" / agreement / f"{version}.json").read_bytes())
source = record["source"]
source_path = source["files"][body_filename(source["files"])]
blob = f'{source["commit"]}:{source_path}'
body = subprocess.check_output(["git", "--no-replace-objects", "-C", str(tree), "cat-file", "blob", blob])
if hashlib.sha256(body).hexdigest() != record["sha256"]:
    raise SystemExit("固定正文摘要不符，停止修订")
working = tree / "agreements" / agreement
(working / body_filename({p.name for p in working.iterdir()})).write_bytes(body)
PY
  python3 -B tooling/yunxia.py agreement --repository "$yunxia_tree" revise --id "$yunxia_id" --base "$yunxia_base" --version "$yunxia_next"
  python3 -B tooling/yunxia.py agreement --repository "$yunxia_tree" inspect --id "$yunxia_id"
)
```

`revise` 绑定基线、设置新目标并清除旧批准。它只对照工作正文，配套资料由维护者逐项核对。对已有审阅快照的基线，按 `source.snapshot.files` 及声明的共享依赖，从同一 `source.commit` 比对定位、设计、审阅、采用指南、案例与模板，包括增加和删除的材料。对于迁移草案，以登记的 `source.files` 取回可核实的原件，对其余材料说明沿用、重写或待核的依据。保留当前 registry 和协议维护元数据，在修订工作树记录本次取舍后再编辑下一版。对象缺失或摘要不一致时，先恢复固定来源并重新核验。

已发布正文的任何改变都需要新版本。用 `inspect` 与协议仓库检查确认新目标、确切基线和更新后的材料，核对旧版本及引用仍可解析。随后按[审阅与冻结](#review)形成新候选。修改工作草案不会自动生成新发布。

<a id="maintenance-state"></a>

## 推荐与维护状态

输入是实际目标版本或维护状态及其理由；按任务选择所需命令：

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" recommend --id example-license --version 1.0.0 --reason 实际推荐理由
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" recommend --id example-license --reason 停止推荐理由
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" retire --id example-license --reason 停止维护理由
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" maintain --id example-license --state active --reason 恢复维护理由
```

recommend只能指向可推荐的正式版，不填version表示停止推荐。retire清除推荐并停止维护，历史记录仍保留；maintain支持active、paused和retired。维护状态、推荐和适配支持分别管理，不因工具升级或新版本发布改变旧项目绑定。

主动撤回分发使用实际决定文件（date、reason、confirmed_by）：

```bash
python3 -B tooling/yunxia.py agreement --repository "$yunxia_protocol" withdraw --id example-license --version 1.0.0 --input /private/withdrawal.json
```

撤回保留原版本和发布证据，停止推荐；不能删除正文来表达撤回，也不自动改变既有项目的采用记录或推定其法律效果。

日期版本在关联工作树中共用同一份撤回决定。若 `sync-latest` 报告 `LATEST_WITHDRAWAL_NOT_IN_CHECKOUT`，先将已有撤回登记合入当前工作树，或按相同日期、主体和理由补记，再核对 `latest/`。

状态调整完成后，用带协议仓库路径的 `inspect` 和协议检查核对当前状态、推荐及保留的引用。`project catalog` 反映来源锁或安装包快照，只有显式更新来源后才包含新的维护状态；不能拿旧快照判定本次修改未生效。不要把停止维护与撤回分发混为同一个决定。

<a id="git"></a>

## Git 阶段约定

本节补充两仓的交付边界。工具仓按[工作入口](../AGENTS.md)取用 Git 规范。独立协议仓按自身入口和工具链锁执行。协议维护工具负责校验、冻结和发布操作，Git 提交与推送由维护者或已获相应授权的 Agent 执行。

- **工具仓**只纳入本次工具、来源锁、随包指令、声明及相应文档和测试。按[改动范围](development.md#checks)验证拟提交的内容。运行 `git ls-files --stage -- repositories/` 应无输出，不能带入子仓内容或 gitlink。
- **协议仓**先确认 `git -C "$yunxia_protocol" rev-parse --show-toplevel` 与目标根目录一致，再用 `git -C "$yunxia_protocol"` 核对下表各阶段。独立保留两个仓库的未提交和已暂存工作。
- **写入前**分开核对已暂存、未暂存和未跟踪内容，检查钩子可能带入的变化。提交后核对父提交、文件树和剩余差异。推送前核实实际目的地、完整目标引用和本次新增历史，分支、候选标签与正式标签分别核对。只推送已审定且获准的对象。

| 节点 | 必须保存的事实 | 下一步 |
| --- | --- | --- |
| 审阅完成 | 正文、完整审阅材料、实际决定及声明的依赖 | 提交后另核冻结条件和授权 |
| 候选冻结 | 候选登记和固定标签 | 核对候选与已有版本说明 |
| 发布准备 | prepared 登记、候选、修订基线和协议元数据 | 核对已推送的登记和依赖标签，满足发布条件后按授权公开 |
| 发布完成 | 已核验的完成回执及该协议的 `latest/` 副本 | 按授权一并提交、推送，再运行发布核验 |
| Skill 接入 | 明确选择的协议目录提交、适配登记及测试 | 提交前验证拟交付内容和独立包，提交后核对实际树，差异影响结果时重建复验 |

提交后记录完整提交 ID。推送后从实际目的地回读目标引用，附注标签另查标签对象和它指向的源码提交。若目标已前移，核对包含关系。超时先查远端，不能盲目重推、强推或替换标签。Git 引用送达、GitHub 附件可取和完成回执同步分别核验。

<a id="resume"></a>

## 继续维护

接手时先核实任务目标、授权、仓库根、分支或分离状态、基线和已有差异。**工具开发**按[检查入口](development.md#checks)继续。**协议维护**另核目标仓入口和工具锁，读取设计与审阅未决项，运行带目标根路径的 `agreement inspect`，核对 registry、标签和必要的远端事实。先处理[中断与恢复](#recovery)，不能以本机 Skill 快照推断发布现状。

分工时约定写入范围和最终整合人。例如，一人维护适配登记，另一人核对固定样例，整合人等输入定稿后再构建独立包、同步声明并联验。同一输出、缓存或暂存区避免多人同时写入。独立复审由未参与相应实现的人完成，修订后复核受影响部分。

交接可直接复用任务回复。注明最新目标和不变项、各仓基线与差异归属、检查所用版本及结果、未决事项、下一步授权和停止条件。输入变化后复验受影响的结论。协议决定继续写入专用审阅材料及登记，私有证据只留受控定位，不另建进度库。

<a id="recovery"></a>

## 异常与恢复

先保留现场，确认失败发生在维护仓库、发布渠道还是目标项目。恢复入口按对象选择：

| 情况 | 处理方式 | 完成判据 |
| --- | --- | --- |
| 维护命令中断后遗留 PID 锁 | 从工具仓库执行 `python3 -B tooling/yunxia.py recover-maintenance --repository "$yunxia_protocol"`；只回收已结束进程的锁，再重试原操作 | 锁恢复结果明确，原操作及相应检查通过 |
| 冻结中断，仅留下原候选标签 | 按 [审阅与冻结](#review) 使用原输入重试，保留标签的原提交 | 候选登记形成且来源核验通过 |
| 本地交付或 GitHub 附件操作中断，完成回执尚未写入 | 按原协议、候选、版本、渠道和决定重试发布；具体条件见上方对应发布流程 | 原交付被核验，完成回执形成；GitHub 还需提交、推送和核验登记 |
| GitHub 回执已写入但未提交或推送 | 核对并提交、推送登记，再执行 `verify-publication` | 远端附件和完成登记同时核验通过 |
| 构建或安装报告需要恢复 | 按错误返回的事务暂存和目标路径核对并恢复；成功后清理临时旧目录，机制见 [开发指南](development.md) | 可用包与原固定摘要一致，再完成构建或安装检查 |
| 目标项目材料写入中断 | 按 [项目事务恢复](../skills/yunxia/references/recovery.md) 对发生中断的采用单元操作 | 原字节与已记录权限恢复，重新扫描并报告检查结果 |

`recover-maintenance` 只处理维护锁。活跃锁保持不动，保留的 guard 文件不是待删除的锁残留；说明见 [开发指南](development.md)。Git对象缺失、摘要冲突或人工修改冲突应根据真实来源处理，不通过删状态、改摘要或覆盖标签绕过。恢复完成前报告已完成和仍待核的部分。

<a id="adaptation"></a>

## 适配与历史保留

发布和 Skill 适配分别验收。人工采用指南按具体协议编写。适配登记绑定协议 ID、版本及正文摘要，按[适配与构建](development.md#适配与构建)验证实际输入和输出。新增支持后重建并核验独立包。仅在获准更新安装时执行[安装与恢复](development.md#安装与恢复)，再从目标端读回验证。

三份历史版本保留imported-draft身份、原有名称、说明、正文摘要和空发布事实。迁移绑定现有Git历史中实际存在的releases路径，原source.path仅作为历史来源注记保留；迁移不补造审阅或正式发布。

协议仓库须保留完整 Git 历史及迁移清单固定的历史来源分支。构建与登记校验需要这些真实对象；浅克隆先补齐历史，缺少对象时明确失败，不自动改 pin、用 HEAD 替代或重新归一化正文。必要历史对象属于引用依赖，不额外生成备份。Skill 的来源更新与构建见 [开发指南](development.md)，离线包不能获知构建后的维护变化。
