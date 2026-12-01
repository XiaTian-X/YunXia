# 命令与输入

下面的 `ENGINE` 表示安装包内 `scripts/yunxia.py` 的绝对路径；源码开发使用 `tooling/yunxia.py`。安装包不依赖源码仓库、Git 或网络。协议目录是构建时的固定快照；从可信维护仓库构建或从核验过的分发渠道安装，包内自带摘要本身不证明发布者身份。

```bash
python3 -B ENGINE project catalog
python3 -B ENGINE project --root /project scan --read-only
python3 -B ENGINE project --root /project scan
python3 -B ENGINE project --root /project select --agreement yunxia-license --version 2026.11.29
python3 -B ENGINE project --root /project questions
python3 -B ENGINE project --root /project answer --input /private/answers.json
python3 -B ENGINE project --root /project generate --mode draft --write
python3 -B ENGINE project --root /project generate --mode adopt --write
python3 -B ENGINE project --root /project verify --artifact /delivery/project.zip
```

命令返回 JSON。退出码 0 表示该命令完成，2 表示结构或业务条件不满足；IO 错误可能为 1。预览不写材料。回答输入放在 `.yunxia/` 或项目外私有临时目录，避免被扫描成项目资产。

<a id="dependency-evidence"></a>

## 依赖证据与支持格式

`scan` 的 `dependency_report` 给出当前采用单元范围内的依赖证据。只核对依赖时，可直接运行下面的命令，按需重复 `--input` 导入已有报告。文件可以在项目外，相对输入路径以命令的工作目录为准。

```bash
python3 -B ENGINE project --root /project dependencies
python3 -B ENGINE project --root /project dependencies --input /reports/cargo.json --input /reports/bom.json
```

| 输入 | 能从该来源核对的内容 |
| --- | --- |
| `Cargo.toml` | 普通、开发、构建及目标平台依赖的声明，含别名、可选项和工作区继承。扫描范围内有相应成员和工作区清单时，可找到继承依据。 |
| `Cargo.lock` 格式 3、4 | 锁定的 crate、版本、来源类别及能唯一对应的依赖边。同名不同版本或来源分别记录。 |
| Cargo metadata JSON 格式 1 | 工作区成员、Cargo 给出的解析关系、节点的 feature 和 crate 的许可字段。仅有包清单时，报告提示缺少解析图。 |
| npm 的 `package-lock.json` 与历史 `npm-shrinkwrap.json` 格式 1、2、3 | 按锁中的安装位置区分同名包；格式 2/3 读取根和包的声明并定位到相应位置，格式 1 读取嵌套项及 `requires`。格式 1 的顶层可以包含提升的传递依赖，直接依赖需结合根项目清单核对。 |
| pnpm 的 `pnpm-lock.yaml` 格式 9.0 | 按 importer 区分工作区的普通、开发和可选依赖。按 snapshot 区分同包同版本的 peer 实例，连接锁内可唯一定位的引用。若锁中列出随包内嵌的依赖，按所列名称检查实际包内的版本与声明。 |
| Yarn 的 `yarn.lock` | 支持 Classic v1 和 Berry 的 `__metadata.version: 8`。用锁内 descriptor 对应选定包，保留别名、可识别的 workspace 引用及 Berry 记录的平台条件；Classic 单凭锁无法判断哪些包是项目直接依赖。 |
| `uv.lock` 格式 1，revision 省略或 0–3 | 按包名、版本及来源区分锁定项。保留工作区信息、marker、可选 extra 和依赖组。多个环境的条目可同时在锁内，核对部署时应选择实际环境。 |
| `poetry.lock` 格式 1.1、2.0、2.1 | 按锁中实际提供的字段读包、版本、依赖、组、extra 和 marker。根项目到各包的直接关系需结合项目清单核对。 |
| Python 标准 `pylock.toml` 或 `pylock.<名称>.toml`，锁版本 1.0 | 保留包条目、环境条件、构件和来源证据。锁声明了包间依赖且能唯一对应条目时记录关系。名称可含连字符，中间只允许一个非空分段，如 `pylock.ci.toml`。 |
| pip 的 `install --report` JSON v1 | 导入一次安装或模拟安装列出的包、版本、请求标记和来源信息。`requested` 表示用户请求，`is_direct` 表示直接 URL 来源。`requires_dist` 是包声明的要求，条件是否满足取决于实际环境或 extra。 |
| SwiftPM 的 `show-dependencies --format json` | 导入包级树，记录根、直接和传递关系。多个父包可指向同一包；本地包缺少语义版本时保留缺失状态。目标产品最终包含哪些文件，还需结合实际构建。 |
| SwiftPM / Xcode 的 `Package.resolved` v1、v2、v3 | 读取扫描范围内的锁文件，也接受显式导入名为 `Package.resolved` 的文件。按 pin 记录身份、来源种类、版本、分支和修订。锁内未给出的包间依赖关系及许可需另找依据。 |
| 各模块的 `gradle.lockfile` | 列出锁定的模块版本及其配置名；外部同名锁文件也可通过 `--input` 导入。不同配置可锁定不同版本。判断具体变体的直接依赖和传递关系时，请使用下面的变体报告。 |
| 允夏 Gradle 变体报告 v1 | 记录模块、实际启用的 AGP 主变体、构建类型、风味和运行时配置。已解析的依赖边、版本约束和未解析项分别输出。 |
| CycloneDX JSON 1.5、1.6 或 SPDX JSON 2.3 | 为任何生态导入报告中列出的组件、报告对象、许可字段和明确的依赖关系。组件列表、组成关系及依赖关系分别呈现；同名组件保留各自在报告中的身份。 |
| `package.json`、`pyproject.toml`、简单的 `requirements*.txt` | 沿用既有静态依赖线索，可与 Rust 清单一起查看。其余已识别清单的解析缺口见各来源的 `issues`。 |

表中的 npm、pnpm、Yarn、uv、Poetry 和 pylock 锁均可直接扫描，也可保留原文件名通过 `--input` 导入。锁格式版本和包管理器版本分别判断。例如 pnpm 10 可以生成格式 9.0 的锁。对未知格式或无法解析的语法，请查看来源的 `issues`。只为能够定位的依赖输出连接；未解析引用和未选定的 peer 要求应按来源中的记录复核。锁文件中的包清单和条件也可覆盖 CI、测试或其他平台。

同目录同时保留两份 npm 锁时，报告分别列出来源；从项目外导入时，同时提供这两份文件即可核对双锁选择。目标安装位置缺席的可选依赖可在报告的 `optional_without_install_location` 中查到。npm 11 优先读取 `npm-shrinkwrap.json`，npm 12 停止读取它。核对实际安装时，请以项目使用的 npm 版本选择相应来源。[npm 11 锁文件](https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/) · [npm 12 的变更](https://docs.npmjs.com/cli/v12/configuring-npm/package-lock-json/#npm-shrinkwrapjson)

pip 和 SwiftPM 的 JSON 使用显式导入，文件名可自定。下例在目标项目自己的环境中生成报告，再由安装了 Skill 的机器读取。pip 示例使用模拟安装，`--ignore-installed` 会把已安装包也纳入此次拟安装列表。SwiftPM 的路径和 URL 按来源区分，输出省略原路径。

```bash
python -m pip install --dry-run --ignore-installed --report /reports/pip.json -r requirements.txt
swift package show-dependencies --format json > /reports/swift.json
python3 -B ENGINE project --root /project dependencies --input /reports/pip.json --input /reports/swift.json
```

按实际项目选择相应命令，并使用可写的报告目录。Python 标准锁中未列出包间依赖时，仍可核对锁定包与适用条件。pip 安装报告的覆盖范围取决于当次参数和环境。[PyPA 锁文件规范](https://packaging.python.org/en/latest/specifications/pylock-toml/) · [pip 安装报告](https://pip.pypa.io/en/stable/reference/installation-report/) · [SwiftPM 包依赖](https://docs.swift.org/swiftpm/documentation/packagemanagerdocs/addingdependencies/)

Cargo 工作区成员覆盖继承依赖的默认 feature 时，留意报告中的冲突提示，并按该成员的 Rust edition 核对 Cargo 导出。CycloneDX 条目只给出 `provides` 时，可以确认它提供哪些组件，依赖状态仍为未知。SPDX 的前置依赖会统一为“使用者 → 所需组件”，并保留原关系名供回查。

**核对 Android 发布变体。** 在目标项目正常使用的 Gradle 构建环境中，将下面的 `:app` 和 `storeRelease` 替换为此次发布的完整模块路径和实际变体名。`SKILL_DIR` 指向已安装的 `yunxia` 目录，输出路径可在仓库外。导出时会配置该 Gradle 项目并解析该变体的依赖；接收报告的机器只需 Python。

```bash
./gradlew --no-configuration-cache -I "$SKILL_DIR/scripts/export-gradle-dependencies.gradle" \
  :app:yunxiaExportAndroidResolution -PyunxiaVariant=storeRelease -PyunxiaOutput=/reports/android.json
python3 -B ENGINE project --root /project dependencies --input /reports/android.json
```

导出器为 Android application、library 和 dynamic-feature 模块登记任务，通过 AGP 的 `onVariants` 取得该变体的 `runtimeConfiguration`。本版以 Gradle 8.13 和 AGP 8.11.1 的 application 工程做真实对照。检查报告的 `android.module`、`android.variant`、`android.configuration` 和 `issues`，确认与此次发布一致。遇到本地文件依赖的覆盖提示时，应核对该变体直接或经其他模块引入的 JAR、AAR 等文件。运行时图描述该构建配置的选定组件，最终随 APK 或 AAB 分发的材料仍按实际产物核对。[随包导出脚本](../scripts/export-gradle-dependencies.gradle) · [AGP Component API](https://developer.android.com/reference/tools/gradle-api/8.11/com/android/build/api/variant/Component)

已有锁文件的 Rust 工程可以在相应工作区用 Cargo 导出 JSON，如 `cargo metadata --format-version 1 --locked`。依赖缓存齐备时可加 `--offline`。若实际构建指定平台或 feature，按实际选项导出；导入单份 metadata 时，可用 `--cargo-target` 和 `--cargo-features` 记下当时的选择。这两项是维护者提供的说明。Skill 在导入时不会重新运行 Cargo。[Cargo 官方文档](https://doc.rust-lang.org/cargo/commands/cargo-metadata.html)

`report_version` 标识报告结构。每份已读来源有 `path`、`sha256`、`components`、`relationships` 和 `issues`。外部报告用文件名、输入序号及摘要标识，各份报告的组件编号只在本来源内有效。请检查每份来源的缺口，即使命令执行成功；普通扫描还会在顶层 `coverage_issues` 列出项目清单的缺口。Cargo 静态文件、上述各生态新增支持的锁文件及导入的 JSON 单份最多 16 MiB，一次最多分析 64 MiB 此类输入。

采用快照记录实际项目文件的字节。单独导入项目外的报告只返回分析结果。报告本身的 SHA-256 标识所读文件，核对某个安装包时还应确认报告对应的构建和产物。根据实际分发的组件检查许可原件及声明位置，再通过 `answer` 记录应保留的材料和公开说明。分析结果不会自行写入 `THIRD-PARTY.md`。

## 回答结构

```json
{
  "confirmed_by": "实际确认者",
  "basis": "内部确认依据",
  "identity": {
    "project_name": "实际项目",
    "licensor": "实际许可人",
    "role": "实际身份或代表关系",
    "public_attribution": "许可人明确指定的公开署名"
  },
  "delivery": {"audience": "实际接收者", "description": "实际交付方式"},
  "assets": [{"paths": ["src/main.py"], "disposition": "selected", "origin": "human", "basis": "实际来源依据"}],
  "adoption": {"authorized": true, "accept_draft": false, "date": "2026-11-29", "snapshot_id": "使用scan返回的值", "agreement": {"agreement_id": "yunxia-license", "version": "2026.11.29", "sha256": "使用catalog返回的完整摘要"}}
}
```

`identity.licensor` 填作出本次授权的个人或组织。`identity.public_attribution` 是可选字段，填写获明确确认、可向接收者展示的原始署名。两者可以不同。新记录和没有此字段的旧记录均可省略该字段，生成声明时只展示已确认的署名。不从许可人名称、身份说明、Git 身份或 AI 使用记录推断公开署名。

再次提交同一许可人的 `identity` 时，省略 `public_attribution` 会保留已有署名及其原确认依据。经确认可传入新署名，或用 JSON 值 `null` 清除本项目的这项记录。同一许可人确认同时调整两栏的写法时，在同一份回答中明确填写新的 `licensor` 和 `public_attribution`，保留名字中的空格与重音。更换许可人时，按新许可人确认的值填写，省略时不沿用原记录。固定文书及第三方声明中的署名按来源随材料保留。

示例中的占位值按实际回答替换。资产 origin 可为 human、ai、mixed、third_party、unknown；disposition 可为 selected、preserve、exclude、pending。unknown 不能直接确认 selected。混合文件可以在 selected 项的 `public_notice` 中列明选入的段落、应保留的来源署名及例外。生成的 `PROJECT-RIGHTS.md` 按文件展示这段公开说明。preserve 需要 `license_files` 指向扫描范围内的原声明，可附 `public_notice`。现有许可证或署名文件改授需要明确 `replace_existing_license: true`，不能从普通扫描推定。身份、交付和来源事实按实际情况提供，不要求把每个字段都一次补齐。

`public_ai_statement`仅用于已经确认可以公开的摘要；内部basis不进入公开材料。`defer: ["identity", "delivery", "adoption"]`表示未知或暂缓，没有授权效果。采用引用与scan快照必须匹配。正式版可使用accept_draft=false；草案需真实接受其草案状态。

## 同一项目的多个采用范围

先设置范围，再扫描和选择；路径是项目相对文件或目录，不接受通配符和私有目录。目录下新增内容会在下次扫描进入待核。

源码仓若仅交付已跟踪文件，可用 `git ls-files -z` 取得实际路径，剔除 Skill 已管理的输出后，给默认 main 单元的 `scope` 逐项传入 `--path`。支持根目录的 `.github/` 普通文件、`.gitignore` 和 `.gitattributes`。跟踪文件增删时更新范围，用 `scan --read-only` 将候选文件与实际交付清单比对，再保存扫描结果。普通项目也可直接指定要交付的路径，无需安装 Git。

```bash
python3 -B ENGINE project --root /project --unit code scope --path src
python3 -B ENGINE project --root /project --unit code scan
python3 -B ENGINE project --root /project --unit code select --agreement yunxia-license --version 2026.11.29
python3 -B ENGINE project --root /project --unit code questions
```

后续answer、generate、verify都携带同一`--unit code`。其他单元同理。main在项目根目录输出；命名单元输出在`licenses/code/`，其正文与声明集中可读。所有单元状态均保存在`.yunxia/`，共用写锁；改一个单元不改另一个单元的采用记录。范围缩小后先重新scan，再确认并生成更新的声明；原路径的历史回答保留，但不再阻止其转入其他单元。旧声明尚未更新时verify-all仍报告过期，不能据新单元通过就宣称全部材料一致。

`units`列出范围和绑定；`verify-all --artifact /delivery/project.zip`合并核对所有已生成采用材料的单元。未生成采用材料的计划或草稿单元单独列在pending_units中，不阻止对其他已有采用材料的验证；all_units_ready只有全部单元就绪且检查通过才为true。所有单元都未生成采用材料时不会返回成功。计划单元的扫描结果不会把交付文件自动计为已经核对，产物中没有被已采用单元覆盖的文件仍报告缺口。单元verify只验证该单元，不应当作整个项目的验证。

<a id="readme-license"></a>

## README 的许可入口与摘要

办理采用时默认核对项目已有的 README。沿用其语言、标题和目录习惯，以及用户明确指定的布局；准确的现有摘要可直接保留。在已有许可章节原位补充或更新对应范围的摘要，保留原作者的其他文字和已有许可说明。仅在缺少对应章节时新建，默认放在项目简介或紧随简介的当前状态之后。有目录或页首导航时复用已有链接，缺少该链接时按原有格式补一项；没有目录的 README 可直接使用章节标题。再次运行时，已准确的文字和链接维持原样。

摘要按材料范围、许可名称和确切版本写明安排。尚在核对的拟授权部分写“拟采用”，已取得明确授权的部分写“已采用”。例如，代码和图片条件不同，分别说明受允夏许可的代码目录和图片原许可的位置。项目已有主许可证时保留原入口，并链接允夏全文的实际独立文件名；命名采用单元使用该单元的声明路径。拟采用阶段只链接接收者能访问的固定版本或公开材料，`.yunxia/` 内的草稿与内部依据留在本地。

对于中文或英文 Markdown README，可先预览 `readme`。例如，下列范围短语适用于已确认仅授权自有代码的项目；首次采用时先生成并核验许可全文及范围声明，再预览正式摘要。

```bash
python3 -B ENGINE project --root /project readme --mode draft --language zh --scope-text 'src/ 中本项目有权授权的原创代码'
python3 -B ENGINE project --root /project readme --mode adopt --language zh --scope-text 'src/ 中本项目有权授权的原创代码'
```

预览会显示摘要、实际链接和拟修改的位置。核对差异后按授权添加 `--write`。同一采用单元已有正式声明时，保留已采用的摘要和链接。交付包通常不含私有采用记录，重新选择协议后也要保留 README 中的既有采用说明；筹备另一范围或版本时，把拟采用安排另行说明。已有标题或位置约定时，可用 `--heading` 指定许可标题；需要新建章节时，可用 `--after` 指定将其放在哪一节之后。多语言项目可用 `--path` 指定对应 README，沿用其语言。已有手写摘要、复杂导航或工具未支持的语言与版式时，按上述规则原位编辑。始终保留原作者的其他内容。

工具只更新自己写入且内容吻合的摘要段落。维护者在摘要里增删文字时，保留原文并就地复核。仅 README 的最后一次编辑尚待同步时，重复相同命令可以返回 `changed: false` 和 `scope_refresh_pending: true`；此时仍需完成范围摘要同步。

README 是项目维护的源文件。已纳入扫描范围的 README 有改动时，运行 `scan`，依据实际授权用 `answer` 更新受影响文件。已确认采用时，同时将采用确认绑定到新快照，再用 `generate --mode adopt --write` 更新范围声明；仍在拟采用阶段时只更新草稿。核对最终 README 的目录入口、公开链接和范围表中 README 的 SHA-256。用 `verify-all` 核验已有采用；有实际目录或 ZIP 时同时传入 `--artifact`。

## 更新和保护

采用项目的正文文件与所选固定版本的格式一致。Markdown 版本默认输出 `LICENSE.md`，纯文本版本默认输出 `LICENSE.txt`。目录中已有项目或第三方的许可证时，使用该版本适配登记中的独立文件名。

文件变化使相关事实或采用快照失效；目录推荐、工具更新不自动改绑定。历史正文移入 Git 管理后，项目状态仍使用原三字段引用，无需改写既有采用记录。缺少旧版本时明确报告，不能自动选择替代版本。生成记录保存适配器标识、实现摘要和工具版本。当前生成记录必须包含适配器信息；工具版本变化不会自动重新授权，明确更新生成物时保存新的记录和前一份材料。

prepared条目尚未完成发布交付，只可查阅；即使存在适配登记也不能生成。withdrawal保留旧版本身份与历史采用核对能力，但阻止新的材料生成。报告目录状态与结构结果时分别说明，不能把旧材料验证通过理解为该版本当前仍被推荐。

手改或缺失的旧输出会阻止覆盖和错误归档。计划后并发修改同样阻止写入。发现历史归档损坏时保留原记录，不能改摘要伪装修复。锁或中断事务按[状态与事务恢复](recovery.md)处理。
