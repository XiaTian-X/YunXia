# 开发、构建与安装

任务入口见 [任务导航](README.md)，输入边界见 [架构与固定来源](architecture.md)。协议设立、审阅、发布和修订按 [维护指南](maintenance.md) 执行；本页维护工具开发、来源更新、适配测试和分发约定。

## 环境与检查

在工具仓库的 Git 工作树根目录运行，准备 Python 3.11+（含 venv 和 pip）、Git 和 Make。写入和恢复需要支持 POSIX 文件锁的系统，如 macOS 或 Linux。确认仓库根目录以及环境、来源和构建目录可写。已有可用的 `.venv` 时跳过第一行。

安装测试依赖时需要能取得指定的包。`source fetch` 联网核对 GitHub 上的固定来源，首次克隆到 `repositories/YunXia-Agreements/`，后续获取对象、远端跟踪分支和标签，保留本地分支和修改。浅克隆还会补全历史。已核验的固定来源可供离线构建，详见[来源更新](#来源更新)。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r tooling/requirements-dev.txt
make test
.venv/bin/python -B tooling/yunxia.py source fetch --id YunXia-Agreements
make check
```

Python 核心使用标准库，完整测试的 JSON Schema 契约检查使用 jsonschema。只读查询不需要 POSIX 文件锁。GitHub 发布另需已认证的 gh。

`make test` 运行使用独立临时协议仓库的基础回归，不要求本工具仓库保留协议正文。`make check` 同时核验工具、文档、来源锁与实际协议集成；源缺失不能静默跳过。协议仓库单独检查：

```bash
python3 -B tooling/yunxia.py check --repository repositories/YunXia-Agreements
```

协议检查不要求目标目录存在工具源码或测试目录。不带 `--repository` 的 `check` 默认检查当前工具仓库；显式给出该参数时默认检查协议，如需从其他目录检查工具仓库，同时传入 `--scope tool`。检查不自动刷新摘要、改变协议身份或创建批准；测试中的发布只针对隔离夹具和模拟远端，不发布实际协议。

<a id="toolchain"></a>

## 准备协议指定的工具链

日常协议维护使用目标仓库 `toolchain.lock.json` 指定的工具来源与完整提交；父工具仓库当前的 HEAD 不自动满足这个要求。先读取锁文件并确认来源属于已确认的工具仓库。协议 registry 中的 `source.commit` 用于取材，不是可执行工具版本。

若现有工具工作区恰好位于锁定提交、远端正确且没有本地改动，可以直接使用它。否则，在协议仓库内准备被忽略的 `.yunxia-tool/` 执行目录；不切换或重置正在开发的父工具仓库。这是用于运行固定工具的工作区，不是备份。

首次准备时，确保 Git 能访问锁定的工具仓库，`python3` 满足该工具版本的要求，且协议仓库根目录可写。在协议仓库根目录运行以下命令。它会创建 `.yunxia-tool/` 并检出锁定提交。已有目录按下文核对，不覆盖。

```bash
(
  set -eu
  yunxia_protocol="$(pwd -P)"
  test "$(git rev-parse --show-toplevel)" = "$yunxia_protocol"
  yunxia_tool_repository="$(python3 -c 'import json; print(json.load(open("toolchain.lock.json"))["repository"])')"
  yunxia_tool_commit="$(python3 -c 'import json, re; c=json.load(open("toolchain.lock.json"))["commit"]; assert re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", c); print(c)')"
  git clone --no-checkout -- "$yunxia_tool_repository" "$yunxia_protocol/.yunxia-tool"
  git -C "$yunxia_protocol/.yunxia-tool" checkout --detach "$yunxia_tool_commit"
  test "$(git -C "$yunxia_protocol/.yunxia-tool" rev-parse HEAD)" = "$yunxia_tool_commit"
)
```

读取 `.yunxia-tool/AGENTS.md` 及该目录中的 `docs/maintenance.md` 后，在协议仓库根目录进行只读检查：

```bash
python3 -B .yunxia-tool/tooling/yunxia.py check --repository "$(pwd -P)"
```

既有执行目录先核对独立 Git 根、origin、HEAD 和工作树；HEAD 必须等于锁定提交。存在本地改动时保留现场，不执行 reset、clean 或强制 checkout。工具链升级是一项明确的维护变更：先验证新的工具提交，再修改并提交协议仓库的锁文件，随后重新核对执行目录。验证候选工具时可以显式使用候选源码进行测试，不能因此产生协议批准或发布事实。

## 来源更新

`source pin` 更新的是离线目录的固定来源。对外分发新版 Skill 前，按实际构建清单核对分发依据：除正式协议包的具名文件，还包括目录记录和 `assets/catalog/objects/` 中用于复核的原始字节。新固定版本的审阅快照可能含采用指南、完整模板、设计、审阅说明和共享依赖。若上游材料要求署名或随附许可，应让接收者能取得相应声明。仅获准转交正文时，须先解决其他实际入包材料的权限，再分发包含这些材料的新包。这项核对由更新目录的维护者完成。

`sources.lock.json` 保存受信任的仓库地址、完整目录提交和所辖协议 ID。本地独立仓库位于 `repositories/<来源ID>/`，由父仓忽略，不能作为缓存删除。`source fetch` 显式获取来源并核验锁定提交；有迁移历史时，也核对远端保留分支确实仍指向固定来源，不能用本地缓存代替远端结果。首次获取会建立独立克隆，工作树位于远端默认分支；已有目录会获取对象、远端跟踪分支和标签，浅克隆还会补全历史。工具保留本地分支和未提交修改。返回的 `working_head`、`working_branch` 描述维护工作树，`commit` 描述构建使用的固定提交；两者可以不同。`fetch` 不改来源锁，构建自身不访问最新分支或替换工作树。子仓缺失、Git 根不匹配或固定对象缺失时应修复实际来源，不能回退父仓或用工作正文顶替。

`source fetch` 和 `source pin` 均联网核对目录提交和无标签的正文来源能否从远端分支或标签追溯，并核对保留分支及登记标签所指的提交。首次获取和已有工作区使用相同标准。普通构建使用本地已取得的固定对象，可离线运行。

需要纳入协议新版本、推荐或撤回变化时，先在协议仓库完成对应维护及必要的提交推送，核对确切目录提交，然后显式更新锁：

```bash
python3 -B tooling/yunxia.py source fetch --id YunXia-Agreements
python3 -B tooling/yunxia.py source pin --id YunXia-Agreements --commit FULL_COMMIT
```

`FULL_COMMIT` 替换为已核对的完整提交，不用分支名或 latest。`pin` 校验后才更新锁，只接受原固定提交的后续历史，拒绝倒退或无关历史。检查返回的新增版本、状态和推荐变化，以及锁文件差异和适配影响，再运行相关测试和 `make check`。来源更新不自动新增适配，不修改旧项目的采用引用，也不创建协议发布。正式版本的目录快照应包含完成回执；历史草案保持原草案身份。

同一协议仓首次收录另一种协议时，在含该协议的固定提交验证通过后，单独把协议 ID 加入对应来源的 `agreements` 列表。`source pin` 只更新提交，保留已选 ID。运行 `python3 -B tooling/yunxia.py project catalog` 核对实际纳入的版本、状态和可用操作。新增协议也要核对各版指南、模板、版本说明和审阅依赖，并同步[随包声明](../skills/yunxia/NOTICES.md)。

## 依赖解析的实施与验收

项目采用引擎从扫描范围读取声明和锁文件。包管理器解析出的关系、已安装环境的清单以及产物 SBOM 都可以作为单独来源引入。实现每种格式时先列出支持的版本、组件标识、能读到的关系和缺失值的语义，再用相应工具生成的样例核对。用户侧入口和具体版本见[依赖证据与支持格式](../skills/yunxia/references/workflow.md#dependency-evidence)。

| 批次 | 实施范围 | 验收重点 |
| --- | --- | --- |
| 首批 · 0.9.6 | Cargo 清单、锁、metadata；CycloneDX 与 SPDX JSON 导入 | 工作区成员继承、同名多版本、目标与 feature、报告局部 ID、关系方向、未知许可与缺失关系。原格式 3 项目继续核验，实际文件变化仍会使原快照过期。 |
| 0.9.7 | Android 主变体运行时图、现代 Gradle 锁、SwiftPM 锁 v1–v3；五生态真实工具对照 | 按模块、渠道和构建类型区分 Android 运行时依赖；按身份、版本、分支与修订核对 Swift pin。 |
| 0.9.8 | pnpm 格式 9.0、Yarn Classic v1 与 Berry 格式 8、uv 格式 1 和 Poetry 锁 | 核对工作区、依赖别名、peer 实例、分组、extra 与 marker；与各包管理器重新生成的锁及原生依赖输出对照。 |
| 0.9.9 | npm 锁和历史 shrinkwrap 格式 1–3、PyPA pylock 1.0、pip 安装报告 v1、SwiftPM JSON 包依赖树 | npm 按安装位置辨别同名实例，pylock 只连接有唯一依据的关系，pip 保留安装范围与条件声明；SwiftPM 保留菱形图的各条边。原生导出的 JSON 只经显式输入读取。 |
| 后续 · 常见锁文件 | 其他 pnpm 与 Yarn 锁格式、Bun、Deno；Python 的 Pipenv；Go modules、Composer、NuGet | 每个声称支持的格式版本分别测试。区分工作区、环境条件、目标框架，以及 Go 校验记录和实际选定模块。 |
| 后续 · 构建工具导出 | Maven、Dart、Flutter、Conan 等生态的原生导出，按需要补充其他 Gradle 配置和 Bundler 等格式 | 核对具体构建配置、运行平台及依赖用途；已有受支持 SBOM 的项目可以直接导入。 |

新解析器只读取明确支持的格式，通过一个来源内的标识连接组件，并保留未解析部分的原因。混合项目、外部报告缺失或过大、同一输入重复运行、离线安装包和已有采用的升级核验均需覆盖。扩展分析时沿用旧快照的确认依据，依赖报告的格式版本可独立演进。

<a id="ecosystem-ci"></a>

### 五生态固定样例与真实工具对照

开发机安装 Python 3.11+ 后，从仓库根目录运行 `make deps-test PYTHON=python3` 即可核对五套[固定样例](../tooling/fixtures/dependencies/)。每套样例只使用本仓为测试编写的项目或包。原生对照在临时目录重建依赖，核对已知组件、选定版本及该来源能提供的关系。离线测试和普通 Skill 使用均无需安装以下五套工具。

| 生态 | 有相应工具时的核对命令 | 与原生工具比较的事实 |
| --- | --- | --- |
| Rust | `python3 -B tooling/ci/verify_ecosystem.py rust` | Cargo 重新生成锁和 metadata，核对工作区依赖的版本、关系与别名。 |
| Android | `python3 -B tooling/ci/verify_android.py` | Gradle 8.13、AGP 8.11.1、JDK 17、SDK 35。核对 `storeRelease`、`communityRelease` 和 `storeDebug` 的原生依赖树及发布配置的锁；已缓存插件时可设 `YUNXIA_GRADLE_OFFLINE=1`。 |
| Python | `python3 -B tooling/ci/verify_ecosystem.py python` | pip 使用临时本地 wheel 源解析普通和可选依赖，将直接声明与安装时引入的传递组件区分。需要支持 `--dry-run --report` 的 pip。 |
| Node | `python3 -B tooling/ci/verify_ecosystem.py node` | npm 从本地自有包重建 v3 锁，分别以 `npm ls` 核对生产和开发组件。 |
| Swift | `python3 -B tooling/ci/verify_swift.py` | SwiftPM 6 和 Git 使用临时本地镜像分别生成三种锁格式，对照 tag、分支和修订。[SwiftPM 上游锁文件实现](https://github.com/swiftlang/swift-package-manager/blob/swift-6.1-RELEASE/Sources/PackageGraph/ResolvedPackagesStore.swift) |

Node 和 Python 的锁文件另有两项原生对照。CI 在临时目录安装固定版本，项目扫描和离线回归使用 Python 标准库。

- Node 使用 pnpm 10.33.0、Yarn Classic 1.22.22 和 Yarn 4.9.4。三者从回环地址上的测试包源重建锁，再以空缓存按仓内固定锁进行冻结安装，两次均按 Node 实际查找包的结果核对。可按工作流安装到临时 npm 前缀，再运行 `python3 -B tooling/ci/verify_node_locks.py --tools <该前缀>`。[pnpm 锁格式](https://github.com/pnpm/spec/blob/master/lockfile/9.0.md) · [Yarn Classic 锁文件](https://classic.yarnpkg.com/lang/en/docs/yarn-lock/) · [Yarn Berry 的读写实现](https://github.com/yarnpkg/berry/blob/master/packages/yarnpkg-core/sources/Project.ts)
- Python 使用 uv 0.12.13 和 Poetry 2.2.1 从本地包重建锁。将两个可执行文件放入 PATH，运行 `python3 -B tooling/ci/verify_python_locks.py`。脚本用 uv 的依赖树区分普通依赖、extra 和依赖组，并用 Poetry 的分组查询和带或不带 extra 的模拟安装核对选择结果。[uv 项目锁文件](https://docs.astral.sh/uv/concepts/projects/layout/) · [Poetry 锁文件实现](https://github.com/python-poetry/poetry/blob/2.2.1/src/poetry/packages/locker.py)

0.9.9 的 npm 对照运行 `python3 -B tooling/ci/verify_npm_graph.py`，核对三种锁格式。Node 作业另用固定的 npm 11.19.1 和 12.2.3 对照同目录双锁的选择。Python 对照在临时环境固定 pip 26.2.1，运行该环境的 `python -B tooling/ci/verify_pylock_reports.py`，从自有本地 wheel 生成标准锁和安装报告。Swift 原生检查沿用 `tooling/ci/verify_swift.py`，另建含共享传递包的测试工程，与导出的包级图对照。离线回归仍只需 Python。

[原生对照工作流](../.github/workflows/dependency-ecosystems.yml) 在推送和 PR 时按改动选择任务。例如仅修改 Android 导出器时运行 Android，对共享扫描器或工作流的修改运行全部五项。手动触发也运行全部五项。Swift 在 macOS 上运行，其他生态使用 Linux。原生任务缺少必要工具时报告失败，普通 `make check` 始终包含离线回归。新增支持时，保留最小可复现输入，记录生成方式，用固定预期和独立的原生输出共同检验。

## 适配与构建

适配规则及支持登记保留在 `tooling/src/yunxia/adapters/`。新增支持时先确认工作流适合该协议，再登记确切引用并补充真实输入和输出测试。命令中的 `AGREEMENT` 和 `VERSION` 分别替换为协议 ID 和确切版本。

```bash
python3 -B tooling/yunxia.py adapter --agreement AGREEMENT --version VERSION --output-name LICENSE.example-1.md
make build
```

上例对应固定正文为 Markdown 的版本。为纯文本版本登记适配时使用 `.txt`。项目已有主许可证时，适配器使用登记的备用文件名保留所选版本的正文及格式。不同协议可能同日发版，备用名应能区分协议及版本。

`adapter` 按协议 ID 选用实现。宽松许可使用 `scope-license-v1`。标识许可 `yunxia-brand-mark-display-license` 使用 `brand-mark-v1`，另核图样与素材版本、用途及公开标注。[品牌标识输入与示例](../skills/yunxia/references/brand-mark.md)

新增支持后，分别核对源码目录和独立包的 `project catalog`。在临时示例项目中检查以下行为。

- 旧项目先运行 `project --root <项目绝对路径> updates`。核对版本说明与材料差异，确认检查前后采用记录和生成物不变。未明示跟随的授权不自动增加选择权。
- 以真实登记的正式版本生成采用材料，逐字节比对正文。分别测试固定版本、明示跟随、既有主许可和多单元交付。使用隔离夹具构造未来版、同日交付和缺失回执等场景，保留真实登记原文。
- 标识图样内容或授权范围变化时，旧快照须失效。核对标识声明、README 摘要及实际交付物，确认软件和标识的授权边界清楚。

元数据不能注入可执行代码。其他工作流须实现和验证后接入；收录或登记支持不改变协议发布状态。协议版本、工具版本、构建目录快照和项目状态格式分别管理；项目状态格式仍为 3，三字段引用不变。

构建读取工具输入和来源锁指定提交中的协议目录，固定正文继续按 registry 的提交、路径和摘要提取。协议工作树的未提交内容不进入包。`dist/skills/yunxia/BUILD.json` 记录分区输入与包内文件摘要；复制结果逐项核对，输入并发变化、缺少资产、额外文件、符号链接或摘要不符不能替换可用构建。

源码入口是 `tooling/yunxia.py`。`sources` 处理固定来源，`catalog` 读取协议事实，`gitstore` 提取原始 Git 对象，`lifecycle` 管理协议阶段，发布模块处理意图与回执，`project` 处理采用项目，`distribution` 组合和验证独立包，`common` 提供共享校验和原子写入。协议历史中的代码不执行。不要在协议库复制工具或第二份适配登记。

## 安装与恢复

先按[环境与检查](#环境与检查)准备工具链和固定来源。以下命令会更新 `dist/skills/yunxia/`，再以 `install --update` 安装到 `$CODEX_HOME/skills/yunxia/`（未设置 `CODEX_HOME` 时为 `~/.codex/skills/yunxia/`）。确认两处均可写。**已有安装会整目录替换，工具不合并本地修改。** 请先保存需要保留的改动。

```bash
make skill-install
```

`skills/yunxia/` 是指令源码，安装使用构建包。包内携带引擎、目录快照和原字节资产，离开两个源码仓库、没有 Git 或网络仍可运行。离线目录只代表构建时状态，不宣称已获知后来的推荐或撤回。

安装前核对构建包与当前固定来源。目标必须在工具源码之外，不能是源码的上级目录；已有非空目录必须确实是 yunxia Skill。替换时只临时暂存旧目录以便完成当前事务，成功后清理，不创建长期 `skill-backups`。失败时根据实际错误路径核对并恢复，仅保留恢复所需现场；不删除已有的历史备份，也不以新备份掩盖未恢复状态。包内摘要核验一致性，来源信任依靠已确认的来源和安装渠道。

安装使用目标父目录中的 `.yunxia-install.guard` 互斥，即使从不同工具工作区发起也不会同时替换目标。这个稳定文件不是待清理缓存，存在不表示当前有人持锁。准备期间、移走原目录后及激活后的原目录发生内容或权限变化时，工具报告 `INSTALL_TARGET_CHANGED`，恢复或保留实际原目录；应核对现场，不能删除新修改后强行重试。

维护锁使用 `.yunxia-maintenance.guard`，项目使用 `.yunxia/lock.guard` 作为保留的进程互斥文件；这些忽略文件不是应当删除的缓存。PID 记录在完整写入后原子创建，恢复持有相同进程锁，损坏记录保留并报错。具体恢复入口见 [异常与恢复](maintenance.md#recovery)。

不生成备份用途的全仓副本、压缩包、Git bundle 或长期安装副本。环境、缓存、发布暂存、构建产物、私有项目状态和检查报告由 `.gitignore` 排除。两个仓库分别检查和提交，父仓提交前核对 `repositories/` 下没有被跟踪的文件或 gitlink。
