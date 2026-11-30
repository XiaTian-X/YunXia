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

再次提交同一许可人的 `identity` 时，省略 `public_attribution` 会保留已有署名及其原确认依据。经确认可传入新署名，或用 JSON 值 `null` 清除本项目的这项记录。更换许可人时，按新许可人确认的值填写，省略时不沿用原记录。第三方声明和署名仍按来源随材料保留。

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

## 更新和保护

采用项目的正文文件与所选固定版本的格式一致。Markdown 版本默认输出 `LICENSE.md`，纯文本版本默认输出 `LICENSE.txt`。目录中已有项目或第三方的许可证时，使用该版本适配登记中的独立文件名。

文件变化使相关事实或采用快照失效；目录推荐、工具更新不自动改绑定。历史正文移入 Git 管理后，项目状态仍使用原三字段引用，无需改写既有采用记录。缺少旧版本时明确报告，不能自动选择替代版本。生成记录保存适配器标识、实现摘要和工具版本。当前生成记录必须包含适配器信息；工具版本变化不会自动重新授权，明确更新生成物时保存新的记录和前一份材料。

prepared条目尚未完成发布交付，只可查阅；即使存在适配登记也不能生成。withdrawal保留旧版本身份与历史采用核对能力，但阻止新的材料生成。报告目录状态与结构结果时分别说明，不能把旧材料验证通过理解为该版本当前仍被推荐。

手改或缺失的旧输出会阻止覆盖和错误归档。计划后并发修改同样阻止写入。发现历史归档损坏时保留原记录，不能改摘要伪装修复。锁或中断事务按[状态与事务恢复](recovery.md)处理。
