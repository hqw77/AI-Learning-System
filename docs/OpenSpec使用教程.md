# OpenSpec 使用教程（DeepSeek Harness 版）

> 在 DeepSeek Harness（DSH）里用 OpenSpec 给「AI 闯关学习系统」做需求驱动的开发。
> 重点：**DSH 没有 `/opsx:*` 斜杠命令**，你是用自然语言 + 技能名驱动，CLI 负责校验与归档。

---

## 一、一句话理解

OpenSpec = 先和你把「要做什么」写成规格，再让 AI 按规格写代码。

```
openspec/specs/            系统今天的行为（正式文档）
openspec/changes/<名字>/   一次待做的改动（提案 → 规格 → 设计 → 任务）
```

代码写完、验证通过后归档，改动才会合进 `specs/`。

---

## 二、本仓库现状（已初始化，不用再装）

| 项 | 状态 |
| --- | --- |
| CLI | `@fission-ai/openspec` **2.3.0**，全局已安装 |
| 初始化 | `openspec init --tools dsh --scope project` 已执行 |
| DSH 技能 | `.agents/skills/` 下 **6 个**：`openspec`、`openspec-propose`、`openspec-apply-change`、`openspec-archive-change`、`openspec-explore`、`openspec-sync-specs` |
| 配置 | `openspec/config.yaml`（schema: spec-driven） |
| 已有能力 | `knowledge-base-documents`、`knowledge-base-quiz-generation`（旧格式，见文末说明） |

如果你换了一台机器，重新装上只要两条命令：

```powershell
npm install -g @fission-ai/openspec
cd D:\github_repository\AI-learning-system
openspec init --tools dsh --scope project
```

> ⚠️ 注意：`init` 迁移到 v2 时会**删除** `.github/prompts/opsx-*.md` 和 `.github/skills/openspec-*`。如果你还要在 VS Code Copilot 里用旧命令，先把这 8 个文件备份出来。

---

## 三、在 DSH 里怎么「发命令」

没有斜杠命令，三种说法都能触发，效果一样：

| 你说 | 会发生什么 |
| --- | --- |
| 「用 `openspec-propose` 帮我加一个错题本功能」 | 直接调用对应技能 |
| 「openspec propose 错题本功能」 | `openspec` 技能负责路由到 propose |
| 「我想加个错题本，先出方案」 | 我自己按 OpenSpec 规则选 propose |

一句话建议：**提需求时把名字带上**（propose / apply / archive），最不容易走偏。

---

## 四、三步流程（在 DSH 里的实际操作）

### 第 1 步：propose（出方案）

你说：

> 用 openspec-propose 做「错题本」：记录答错的题目，支持复习和移除。

我会做这些事（你只需要审文件）：

```powershell
openspec new change "add-wrong-answer-book"        # 建变更目录
openspec instructions proposal --change "..." --json   # 按 schema 取模板
openspec status --change "..." --json                   # 看产物依赖顺序
openspec instructions specs --change "..." --json
openspec instructions design --change "..." --json
openspec instructions tasks --change "..." --json
```

产出：

```
openspec/changes/add-wrong-answer-book/
├── .openspec.yaml
├── proposal.md                    为什么做、做什么、涉及哪些能力
├── specs/wrong-answer-book/spec.md 需求 + WHEN/THEN 场景（新格式必须有 Purpose）
├── design.md                      技术决策、风险、迁移与回滚
└── tasks.md                       带 checkbox 的任务清单
```

你可以直接改这些 md，改完说「继续」。

### 第 2 步：apply（按任务写代码）

你说：

> apply 这个变更

我会：

1. 读 `tasks.md`，按顺序实现；
2. 每完成一条就把 `- [ ]` 改成 `- [x]`；
3. 跑对应的验证命令（测试、接口、构建）；
4. 遇到与规格冲突的地方**停下来问你**，不擅自改需求。

### 第 3 步：archive（归档）

你说：

> archive 这个变更

```powershell
openspec archive add-wrong-answer-book
```

归档会把 delta 规格合进 `openspec/specs/`，并把变更目录移到 `changes/archive/`。

---

## 五、真实案例：本仓库刚做完的一次

变更：`add-eval-repeated-runs`（评测支持重复运行与基线对比）

| 步骤 | 结果 |
| --- | --- |
| `openspec new change` | 建目录，proposal 就绪 |
| 写 `proposal.md` | 22 行：Why / What Changes / 新增能力 `quiz-evaluation` / Impact |
| 写 `specs/quiz-evaluation/spec.md` | 42 行：6 条需求 + 11 个 WHEN/THEN 场景 |
| 写 `design.md` | 73 行：D1 存档分组、D3 flaky 三分、D4 阈值对比、风险与回滚 |
| 写 `tasks.md` | 13 个任务，每条都带验证方式 |
| 校验 | `openspec validate add-eval-repeated-runs --strict` → **valid** |

可复制的检查命令：

```powershell
openspec status --change "add-eval-repeated-runs"
openspec validate add-eval-repeated-runs --strict
openspec show add-eval-repeated-runs
```

---

## 六、CLI 速查（在 DSH 终端里跑）

| 命令 | 用途 |
| --- | --- |
| `openspec list` | 列出进行中的变更 |
| `openspec list --specs` | 列出已有能力 |
| `openspec show <变更名>` | 看某个变更/规格的详情 |
| `openspec validate <变更名> --strict` | 校验格式（建议每次都加 `--strict`） |
| `openspec status --change <变更名>` | 看 4 个产物完成进度 |
| `openspec view` | 交互式看板 |
| `openspec archive <变更名>` | 归档并合并 spec |
| `openspec doctor` | 检查 OpenSpec 根健康度 |

> PowerShell 下这些命令会把进度信息写到 stderr，看起来像红色报错，**其实是正常输出**，看最后一行结论即可。

---

## 七、和网上旧教程的对照

| 旧教程（Copilot / Claude Code） | DSH 里的做法 |
| --- | --- |
| `/opsx:propose 需求` | 「用 openspec-propose 做：需求」 |
| `/opsx:apply` | 「apply 这个变更」 |
| `/opsx:archive` | 「archive 这个变更」 |
| `.github/prompts/opsx-*.md` | `.agents/skills/openspec-*/SKILL.md` |
| 斜杠命令补全 | 技能目录（DSH 自动加载） |

---

## 八、常见问题

**1. `openspec validate --all` 报错说缺 Purpose？**
仓库里 2 个旧规格是 2026 年旧格式（没有 `## Purpose` / `## Requirements`），`--all` 会一直红。校验单个变更即可：`openspec validate <变更名> --strict`。要修旧规格是另一件事，别混进新变更。

**2. 技能列表里没有 openspec？**
确认 `.agents/skills/` 存在，且当前会话是新的（技能在会话启动时加载）。

**3. 想多几个工作流（new/continue/ff/verify/onboard/bulk-archive）？**

```powershell
openspec config profile
```

**4. 想去掉遥测提示？**

```powershell
$env:OPENSPEC_TELEMETRY = "0"
```

**5. 变更目录要不要提交 git？**
建议实现完成后和代码一起提交；只想留痕也可以先单独提交 `openspec/changes/<名字>/`。

**6. 能不能跳过写规格？**
纯重构/文档类改动可以在 `.openspec.yaml` 里设 `skip_specs: true`，`openspec validate` 会放行。但涉及行为变化的功能，必须有 spec。

---

## 九、推荐的日常节奏

```
想清楚（explore，可选）
   ↓
propose：我写 4 个文件 → 你审 → 改到你满意
   ↓
apply：按 tasks.md 实现，边做边勾选，边跑验证
   ↓
archive：合并 spec，变更移入 archive
```

**一个任务只走一套流程**：需求与规格用 OpenSpec；实现纪律（TDD、根因调试）交给 Superpowers 或你自己，两者不要同时开 plan。
