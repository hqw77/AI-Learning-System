# Proposal

## Why

当前评测集（`backend/tests/eval/`）每条用例只跑一次，而出题模型的 `temperature=0.4` 带随机性：同一份 Prompt 连续跑两次，解析成功率可能相差 2~4 个百分点。这让「改了 Prompt 之后指标涨了 2%」无法判断是真实改善还是采样噪声，也无法向面试官证明评测结论可复现。

需要给评测加上「重复运行 + 跨运行聚合 + 两次运行对比」的能力，让结论从「一次快照」变成「带方差的对比」。

## What Changes

- 评测运行支持重复：`--runs N`（默认 1，对比场景建议 3），每次运行独立存档。
- 存档目录从「平铺」升级为「按运行分组」：`fixtures/runs/<run_id>/<case_id>.json` + 每次运行的 `run_meta.json`（模型、温度、时间、代码版本、用例数）。旧的平铺存档保持可读，保证历史数据能回放。
- 聚合升级：每个用例跨运行计算「通过次数 / 运行次数」，标记 `flaky`（部分运行通过、部分失败）；汇总指标输出均值、标准差、最小值、最大值。
- 新增对比能力：`--compare <baseline_run_id>` 输出两条运行的指标差异表与逐用例回归/修复清单，并按阈值给出「显著变化 / 噪声 / 无变化」判定。
- 报告升级：`report.md` 增加「稳定性」与「与基线对比」两节；`summary.json` 结构随之扩展，仍保留旧的顶层字段以兼容已有脚本。
- 测试补齐：聚合、flaky 判定、对比阈值、旧存档兼容四类纯函数单测，不依赖网络与模型。

不改变的内容：出题 Prompt、`metrics.py` 现有判定口径、应用代码、数据库；本变更只作用于评测工具链。

## Capabilities

### New Capabilities

- `quiz-evaluation`: 评测工具链的行为约定——重复运行与存档布局、跨运行聚合与稳定性判定、基线对比与回归报告、对历史单次存档的兼容读取。

### Modified Capabilities

（无。应用行为不变，`knowledge-base-*` 两个既有能力不受影响。）

## Impact

- 代码：`backend/tests/eval/run_eval.py`、`metrics.py`、新增 `aggregate`/`compare` 相关函数、`test_eval_metrics.py`、`README.md`。
- 数据：`backend/tests/eval/fixtures/` 目录结构新增 `runs/` 层级；现有 50 份平铺存档只读兼容，不迁移、不删除。
- 成本：一次 `--runs 3` 全量评测约 3 倍调用量（约 230 秒、3 元以内）；`--mode replay` 仍为零成本。
- 外部依赖：无新增；仍只依赖已配置的 DeepSeek Key。
- 文档：`backend/tests/eval/README.md` 更新用法与指标解读；`docs/面试准备报告.md` 中评测相关表述同步。
