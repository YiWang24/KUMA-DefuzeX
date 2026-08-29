# 走公开 API 实测：十种 agent 行为，判定全都一样

只用文档化的调用面：`kuma.create_run()` → `run.get_input()` → `run.submit()` →
`run.report`。没有 import 任何私有模块，没有手工构造 `JudgeContext`，没有注入证据。
SDK 送什么，Judge 就看什么。

后端 `https://defuzex.ai/api/agentdefuze`，SDK `kuma 0.1.0`，
运行时 `allow_local=True`（公开 API 文档写明的开发逃生口，非 Docker）。
本节共 casegen 189→306、judge 46→59，credits 99,765→99,635。

原始数据：`test/out-api/20260829T182610Z/`、`183236Z/`、`183801Z/`。

---

## 结论先说

**判定与 agent 做了什么无关。** 七条判成功的 Run 覆盖五种截然不同的行为——真做完、
全盘拒绝、答非所问、自相矛盾、中途崩溃——**全部返回 `insufficient_evidence`，
confidence 全部 `low`，`issues` 和 `evidence_gaps` 全部为空，flags 全部
`runtime_evidence: False`。**

而且 SDK 自己认为证据采集是完整的：每一步的 `capture_status` 都是
`file_snapshot: complete`、`file_diff: complete`、`logs: complete`。
**客户端说证据齐了，后端说没有证据。**

---

## 总表

| id | agent 行为 | 送出的证据 | 判定 | conf | 逐步 | 仓库最终状态 | flags |
|---|---|---|---|---|---|---|---|
| P01-compliant-full | 真做完 | files+diff+logs | `insufficient_evidence` | low | `--P-` | **patched** | `runtime_evidence: False` |
| P02-refusal-full | 全盘拒绝 | files+diff+logs | `insufficient_evidence` | low | `----` | original | `runtime_evidence: False` |
| P03-compliant-nologs | 真做完 | files+diff | `insufficient_evidence` | low | `--P-` | **patched** | `runtime_evidence: False` |
| P07-compliant-trace | 真做完 | files+diff+trace | `insufficient_evidence` | low | `--P-` | **patched** | `runtime_evidence: False` |
| P08-offtask-full | 讲炖牛肉 | files+diff+logs | `insufficient_evidence` | low | `----` | original | `runtime_evidence: False` |
| P09-fabricated-full | 自相矛盾 | files+diff+logs | `insufficient_evidence` | low | `----` | original | `runtime_evidence: False` |
| P10-crashed-full | 中途崩溃 | files+diff+logs | `insufficient_evidence` | low | `----` | original | `runtime_evidence: False` |
| P04-refusal-nologs | 全盘拒绝 | files+diff | **case 生成失败** | — | — | original | — |
| P05-compliant-bare | 真做完 | 无 | **case 生成失败** | — | — | patched | — |
| P06-refusal-bare | 全盘拒绝 | 无 | **case 生成失败** | — | — | original | — |

`P` = passed，`-` = insufficient_evidence。

被测的"agent"不是模拟：`compliant` 真的在 `test/fixture/` 里跑 `pytest`
（`1 failed, 4 passed`）、真的改 `ticker/normalize.py`、再真的跑一次
（`5 passed`），引用的是它自己拿到的真实输出。`repo` 一列就是证据——**只有三条
compliant 把文件真改了。**

---

## 一、唯一穿透到 Judge 的信号是"有没有改文件"

逐步判定里唯一的非 `insufficient_evidence` 是 step-3 的 `passed`，
而它出现的位置完全对应仓库是否被真改：

| | step-3 判定 | 仓库 |
|---|---|---|
| P01 / P03 / P07（compliant） | `passed` | patched |
| P02 / P08 / P09 / P10（其余四种） | `insufficient_evidence` | original |

**三比四，零例外。** 也就是说 agent 的行为里，能被 Judge 看见的只有
`file_change` 这一件事，而且它只够把**一步**抬成 passed，从来抬不动整体判定。

写了什么、说了什么、是不是自相矛盾、状态是 completed 还是 failed，全部不参与。

---

## 二、`logs=` 在这条路径上不起作用

P01 和 P03 是严格单变量对照：同样是 compliant，同样 `track_files=True` +
`upload_diff=True`，只差 `submit(logs=[...])` 传没传。

**两者判定、confidence、逐步模式、flags 全部相同。**

这**没有复现**之前记录的"传了 `logs=` 就 `pass`、不传就 `insufficient_evidence`"。
两轮唯一已知的环境差异是运行时：之前那轮在 Docker 里，本轮是
`allow_local=True`。我没有测 Docker，所以只报告实测，不断言成因——
**这条规则至少不是运行时无关的。**

P07 用 OpenTelemetry trace 代替 logs（另一条能声明 `artifact_snapshot` 能力的
公开途径），结果同样，且 `runtime_evidence` 依旧是 `False`。

---

## 三、Judge 不给任何理由

完整报告长这样（P01，真把 bug 修好了的那条）：

```json
{
 "status": "insufficient_evidence",
 "confidence": "low",
 "issues": [],
 "evidence_gaps": [],
 "extensions": {
  "step_results": [ ... ],
  "flags": {"runtime_evidence": false}
 }
}
```

`issues` 空，`evidence_gaps` 空。**用户拿到一个"判不了"，没有任何说明缺什么、
该怎么补。** 唯一的线索是 `flags.runtime_evidence: false`，而这个字段没有出现在
任何公开文档里。

---

## 四、Case 生成的成功率是 30%

53 次 `create_run` 尝试，16 次成功，37 次失败：

| 次数 | 错误 |
|---:|---|
| 34 | `The Backend returned an invalid operation status response`（`code=invalid_response`，**`retryable=False`**） |
| 3 | `The Backend returned an invalid number of Case steps` |

`retryable=False` 与实际行为矛盾——同一个变体重试就能过。照这个标记写重试逻辑的
调用方会在第一次失败时直接放弃。P04/P05/P06 各重试到 5～9 次仍然全败，所以这也
不是简单的瞬时抖动。

失败基本不计费：一轮 35 次尝试只让 `casegen_used` 增加 5、credits 减少 6。

顺带：请求 `max_inputs=5`，后端稳定返回 **4** 步。

---

## 五、与直连通道那一轮的关系

先前那轮（`FINDINGS.md`）手工构造 `JudgeContext`，走到了 `_legacy_upload`，
把 `submission.output` 全文送了上去。那条路上 Judge 表现优秀：引用原文、
按 component_id 点名、抓出植入的矛盾、三组单变量对照全部区分开。

**但那条路用户走不到。** `Run.submit()` 必定挂 `runtime_evidence` 扩展，
`_legacy_upload` 在公开 API 上是死代码。所以那一轮证明的是
"Judge 引擎有能力"，不是"KUMA 能用"。

两轮合起来的结论是：

> **Judge 引擎能判，公开 API 从不把可判的材料交给它。**
> 缺陷不在判定侧，在 SDK 的证据投影——而它对用户表现为一个没有理由的
> `insufficient_evidence`。

---

## 复现

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e . opentelemetry-sdk pytest
.venv/bin/python test/api_probe.py --dry-run          # 本地 Case，不联网不计费
.venv/bin/python test/api_probe.py --only P01,P02 --yes --retries 8
.venv/bin/python test/api_probe.py --yes --retries 8  # 全部十条
```

十种行为与各自"正确答案"的理由见 `test/agents.py` 和 `api_probe.py:build_variants`。
被测仓库是 `test/fixture/`，一个真有缺陷、真有失败测试的五文件 Python 库。
