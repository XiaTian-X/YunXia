# 品牌标识的采用

先确定是由许可人对图样作出授权，还是项目仅使用或转交已经获准使用的标识。后者在项目中保留原声明、署名及适用条件，按[保留原许可的流程](workflow.md#回答结构)记录来源。项目维护者不能替原许可人开放头像、发行身份或版本选择权。

## 由许可人作出声明

`brand-mark-v1` 适合在一个采用单元中记录同一许可人、采用日期和版本策略下的多份图样。区分软件、标识和字体等材料的许可。建议在[独立的采用单元](workflow.md#同一项目的多个采用范围)处理标识。下例中的 `ENGINE` 为安装包内 `scripts/yunxia.py` 的绝对路径。

```bash
python3 -B ENGINE project catalog
python3 -B ENGINE project --root /project --unit marks scope --path artwork
python3 -B ENGINE project --root /project --unit marks scan
python3 -B ENGINE project --root /project --unit marks select --agreement yunxia-brand-mark-display-license --version 2026.12.12
python3 -B ENGINE project --root /project --unit marks questions
```

首次采用时确认许可人、权限、图样与素材版本、所指对象和确切许可版本。单元中仅选入实际授权的文件，软件单元不要重复选入。旧版 `2026.11.30` 只能按固定版本办理。新版未明示允许跟随的有效授权也按固定版本处理。选择后续版不会改变图样、账号、视觉规范、已有补正期限或发行主体。

下例为虚构的回答片段。把 `brand_mark` 放在 [answer 输入](workflow.md#回答结构)的顶层，另填确认依据、身份、交付和逐文件事实等。只填已经确认可公开的内容。采用前另核快照及真实授权，不能把下列样例当作授权记录。

```json
{
  "brand_mark": {
    "artwork/round.svg": {
      "sha256": "d202416fb07d71091f0e47b72182cafbe5aa1dfad44e25e65b69d36efe8ef1cd",
      "variant": "圆形单色版",
      "material_version": "r1",
      "subject": "示例天文社",
      "source": "《示例天文社图样集》r1 附件一，图样及声明随附",
      "scope": "就本社有权许可的图稿按许可证如实指称和展示。",
      "visual_standard": "随附《标识用法》第一版第 3 页",
      "avatar_accounts": "限本社运营的示例账号 @example-club 使用此图样。"
    }
  }
}
```

## 字段与核对

每次提交 `brand_mark` 时提供该单元完整的图样映射，键是相对项目根目录的文件路径，与 `assets` 中 `selected` 的文件一一对应。每个字段使用非空字符串。以下六项供工具定位和核对声明，手工采用仍以相应许可证为准。

| 字段 | 填写内容 |
| --- | --- |
| `sha256` | 复制本次扫描中该路径的原始字节摘要，使用 64 位小写十六进制。 |
| `variant` | 具体图样或变体。单一图样也可写名称。 |
| `material_version` | 图样的素材版本，与许可证版本、应用版本分别记录。 |
| `subject` | 图样指代的个人、公开账号、组织、品牌或项目，也可引用许可人认可的固定记录。 |
| `source` | 许可人指明的图样来源和声明位置。可用能定位原图的随附记录。 |
| `scope` | 该许可人有权授予的权利、用途、适用范围及限制。 |

按实际决定添加可选字段。未明确的用途不从文件名、收录或展示事实推定。

| 字段 | 何时使用 |
| --- | --- |
| `visual_standard` | 引用视觉规范时，写明固定版本及可取得的位置。 |
| `avatar_accounts` | 指定头像用途时，列明认可的账号、运营者范围和条件。 |
| `shared_avatar` | 明确允许第三方将该图用作自己的头像时，写明账号范围、位置和条件。 |
| `official_use` | 指定项目身份或官方发行时，说明认可的主体、位置、范围及可核对的发布依据。 |
| `attribution` | 该图另有指定署名时逐字保留。统一署名可在 `identity.public_attribution` 记录。 |
| `exceptions` | 列明排除的元素、适用的既有声明、第三方材料及各自依据。 |

同一图样需要多位许可人、不同用途有不同策略或多个独立授权时，按原声明逐项人工核对并附上相应材料。不能用一行替代多个决定。涉及肖像、第三方图形或字体时，分别核实实际权限。第三方重打包、分叉或自行构建时，核实身份位置上的图样是否另有授权。

## 生成与交付

后续命令均使用相同的 `--unit marks`。先通过 `answer` 记录已核实的事实，再用 `generate --mode draft` 预览。图样缺失、文件内容改变或仍留有已移出范围的图样时，先按 `questions` 提示核对对应路径、更新范围和映射。不要只替换摘要。

确认采用后预览 `generate --mode adopt`，仅在获准写入时添加 `--write`。图样明细进入 `licenses/marks/PROJECT-RIGHTS.md`。核对[README 的许可入口](workflow.md#readme-license)、每个标识的所指对象、署名及交付位置，确认离线接收者能查到适用的许可全文、来源、采用声明和所引附件。对多个采用单元执行 `verify-all`。交付前再核对实际目录或 ZIP。工具核对文件与记录的一致性，指定账号、官方身份及其他授权依据仍需人工核实。
