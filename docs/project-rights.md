# 本仓库的来源与范围

本仓库维护协议管理工具、通用说明、适配器、Skill 和测试。协议正文及其维护事实由独立的 [协议仓库](https://github.com/XiaTian-X/YunXia-Agreements) 维护。拆仓时保留了原有材料和历史记录。

2026 年 12 月 13 日，夏 Xià 以个人身份就本仓有权处分的原创工具、Skill、维护文档、测试及配置采用《允夏宽松许可证》`2026.12.12`。本次交付选用该基准版。接收者可在逐文件声明列明的范围内完整选用该版或同一协议 ID（`yunxia-license`）的任一后续正式版。2026 年 11 月 30 日按 `2026.11.29` 作出的原授权继续适用于当时的范围。[许可证全文](../LICENSE.md) · [逐文件授权范围与选版声明](../PROJECT-RIGHTS.md) · [第三方与保留声明](../THIRD-PARTY.md)

[来源索引](provenance.json)保留实际观察到的 AI 制作事件、既有证据与未知事实。拆分前的文件和登记可从原 Git 截止提交查看，协议仓库的迁移清单保留来源和摘要。此前已记录的备份事件和证据定位作为历史事实保留，后续维护不再创建备份。

夏 Xià 确认，本项目由其个人提出想法，使用 OpenAI 的 AI 工具实现。许可人就其有权处分的材料作出授权，现指定的公开署名为 夏 Xià。AI 制作经过与个别外来材料的权限分别记录，外来原文、示例所引材料及原有保留项依各自依据处理。[AI 使用说明](../AI-USAGE.md)

工具核心以 Python 标准库实现；JSON Schema 契约测试依赖 jsonschema。维护和构建调用系统 Git，GitHub 发布调用系统 gh；离线采用不需要这两者。源码和安装 Skill 不附带第三方解释器、Git、gh 或 jsonschema 实现。

官方资料和其他许可的引用用于研究，不表示其全文按允夏协议授权。原有来源与权限中的未知事实不会因拆仓或检查通过而被认定解决。私人合同、账户信息及完整提示词不自动进入公开材料。

## 随源码和离线包交付的材料

- **历史记录。** `docs/provenance.json` 记载当时的制作、权属核对和依赖证据。其原文、旧引用和历史结论依原有依据保留。源码锁、适配登记和测试中的协议引用均指向其各自的固定版本。测试使用的虚构授权、署名和 SPDX 示例只用于预期行为核对。
- **依赖与品牌。** CI 使用 GitHub Actions 的 checkout、setup-python、setup-node、setup-java 和 Gradle 的 setup-gradle。五生态对照调用相应的外部工具链，仓内测试项目、样例包和 Gradle 导出脚本中的自有原创部分按逐文件范围声明处理。维护命令调用系统 Git 和 GitHub CLI，开发测试另行安装 jsonschema。上述第三方工具的实现按各自渠道取得。表格中引用的第三方名称、规范和外来文字依各自条件处理。首页原样展示允夏品牌标识，收到源码不包含标识文件或字体。[基础 CI](../.github/workflows/check.yml) · [生态对照 CI](../.github/workflows/dependency-ecosystems.yml) · [测试依赖](../tooling/requirements-dev.txt) · [品牌方现行说明](https://github.com/XiaTian-X/xia-logo) · [早期使用声明](https://github.com/XiaTian-X/xia-logo/blob/b194aa77696333c1047fc5f83fad4a057e468f18/README.md#L66-L73)
- **离线 Skill。** 包内 `LICENSE.md` 和 `NOTICES.md` 可离线查阅。上述选版声明适用于本仓有权授权的原创指引、配置和引擎实现。2026 年 11 月 30 日，夏 Xià 另行授权其有权处分的目录材料随官方离线 Skill 包原样复制、分发，并保留原有声明及例外。这包括包内实际收录的固定版本、审阅与设计快照、模板、独立或内嵌的版本说明。单独使用材料时按其已有许可或另行取得的依据处理。[随包声明](../skills/yunxia/NOTICES.md) · [构建和安装流程](development.md)
