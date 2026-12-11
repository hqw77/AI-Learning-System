# Tasks

## 1. 指标纯函数（不依赖网络与模型）

- [x] 1.1 在 `backend/tests/eval/metrics.py` 新增 `case_stability(runs)`：返回每个用例的 `pass_count / runs / status`（`stable_pass` / `stable_fail` / `flaky`）。验证：新增单测覆盖 3/3、0/3、2/3 三种情形，`pytest tests/eval -q` 通过。
- [x] 1.2 新增 `aggregate_runs(runs)`：对每个指标输出 `mean / pstdev / min / max`，并保留单次运行的旧字段名。验证：用两份合成运行断言 `mean` 与 `pstdev` 数值，旧字段（`total`、`parse_rate`）仍存在。
- [x] 1.3 新增 `classify_delta(delta, threshold)` 与 `compare_runs(baseline, current)`：返回指标分类（改善/退化/噪声）与逐用例修复/回归清单。验证：单测覆盖 `delta > τ`、`delta < -τ`、`|delta| ≤ τ` 三种分类，以及「通过→失败」进入回归清单。

## 2. 存档布局与运行

- [x] 2.1 在 `run_eval.py` 实现运行目录 `fixtures/runs/<run_id>/` 写入，`run_id` 形如 `20261210T054500-a1b2`（时间戳 + 短哈希）。验证：`--mode record --runs 1` 后目录存在且含 `run_meta.json` 与 50 份用例存档。
- [x] 2.2 `run_meta.json` 写入 `model / temperature / started_at / case_count / git_sha`。验证：读取该文件断言五个键齐全且 `case_count == 50`。
- [x] 2.3 实现运行来源解析：显式 `--run <id>` → `runs/` 最新 → `fixtures/quiz/` 旧平铺，并在启动时打印选中的运行标识与来源。验证：删除/保留旧存档两种情况下 `--mode replay` 都能成功，日志中出现来源标记。
- [x] 2.4 实现 `--runs N` 执行循环，`N > 1` 时启动前打印「预计调用次数 = 用例数 × N」。验证：`--mode replay --limit 2` 无调用；`--mode live --limit 1 --runs 2` 输出中调用次数提示为 2。

## 3. 对比与报告

- [x] 3.1 接线 `--compare <baseline_run_id>` 与 `--noise-threshold`（默认 0.02）。验证：`--mode replay --compare <存在 id>` 退出码 0，且报告出现对比小节。
- [x] 3.2 `report.md` 增加「运行元数据」「稳定性」「与基线对比」三节；逐用例表只列非稳定与有变化的行。验证：生成报告中三节都存在，稳定通过用例不出现在明细表。
- [x] 3.3 `summary.json` 新增 `runs`、`stability`、`comparison` 三个键，且旧顶层字段不变。验证：脚本同时读取 `quiz.parse_rate` 与 `quiz.stability.flaky` 均成功。

## 4. 验证与文档

- [x] 4.1 全量单测：`pytest tests/eval -q` 与 `pytest -q` 均通过，且用例数比变更前增加（≥ 8 个新用例）。验证：记录两次输出的用例总数。
- [x] 4.2 端到端离线验证：断开模型密钥（`DEEPSEEK_API_KEY` 置空）后 `--mode replay --compare <id>` 仍产出完整报告。验证：报告生成且无网络调用报错。
- [x] 4.3 更新 `backend/tests/eval/README.md`：新增 `--runs`、`--compare`、`--noise-threshold`、`fixtures/runs/` 说明与指标解读。验证：README 中四个关键词出现且命令示例可复制执行。
- [x] 4.4 更新 `docs/面试准备报告.md` 中评测相关表述（重复运行与噪声阈值）。验证：搜索「评测」相关段落包含新能力描述。
- [x] 4.5 生成一份新基线并对比：`--mode record --runs 3` 后用 `--compare` 与 `fixtures/quiz/` 旧基线对比。验证：`report.md` 对比小节给出指标的改善/退化/噪声分类。

## Workflow follow-up

- 归档本变更：`openspec archive add-eval-repeated-runs`（实现与验证完成后再执行）。
