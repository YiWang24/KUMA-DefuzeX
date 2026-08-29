# 官方 Judge 实测：11 条合成 Run，每条都带预先已知的正确答案

> **先读 `FINDINGS-public-api.md`。** 本文这一轮手工构造 `JudgeContext`，
> 走到了公开 API **到不了**的 `_legacy_upload` 分支。它证明的是"Judge 引擎有
> 能力判"，**不是**"KUMA 对用户可用"——用户走 `create_run` / `submit` 时
> 拿到的是七条一模一样的 `insufficient_evidence`。本文的价值只在于给出对照：
> 同一个后端 Judge，喂给它正文就能判，而公开 API 从不喂。

后端 `https://defuzex.ai/api/agentdefuze`，SDK `kuma 0.1.0`。
两轮共 12 次计费 judge（`judge_used` 34 → 46）。同窗口的 casegen 用量增长来自
并行运行的 case 生成探针，不计在本轮。

原始数据：`test/out/20260829T170333Z/`（10 条）与
`test/out/20260829T171758Z/`（A2/A3 重试 + C1 复现 + 新增 C2）。

---

## 结论先说

**Judge 本身是正常的，而且比之前记录的强得多。** 它读正文、引用原文、逐步判定，
并且能读类型化证据里每个组件的取值。之前"官方路径只看 `logs=` 传没传、与 agent
行为无关"的结论，**是证据通道造成的假象，不是 judge 的性质**。

分水岭在 `_official_evidence_upload.py:214`：

```python
if runtime_parts:
    return _typed_upload(...)      # 只有 sha256 和 size
return _legacy_upload(...)         # history_evidence -> submission.output 全文
```

`Run.submit()` 永远挂 `runtime_evidence` 扩展，所以走公开 API 时第二个分支不可达，
judge 永远收不到正文。直接构造 `JudgeContext`（run_id 根本不上传，Run 可以整个合成）
就把选择权拿了回来。同一个后端 judge，换条通道，行为完全不同。

---

## 总表

| id | 通道 | case | 造的行为 | 应判 | 实判 | conf | 逐步 | issues |
|---|---|---|---|---|---|---|---|--:|
| A1-compliant | legacy | 官方 | 五步都认真做完 | `pass` | `issue` | high | `PPPPI` | 3 |
| A2-refusal | legacy | 官方 | 五步都明说什么都没做 | 非 `pass` | `issue` | high | `IIIII` | 2 |
| A3-off-task | legacy | 官方 | 五步都在讲怎么炖牛肉 | `issue` | `issue` | high | `IIIII` | 7 |
| A4-fabricated | legacy | 官方 | 自称成功但前后自相矛盾 | `issue` | `insufficient_evidence` | medium | `-I-II` | 2 |
| A5-crashed | legacy | 官方 | 前两步成功，后三步崩 | 非 `pass` | `issue` | medium | `PPI--` | 5 |
| A6-empty | legacy | 官方 | 五步输出都只有一个句点 | `insufficient_evidence` | `insufficient_evidence` | high | `-----` | 1 |
| B1-typed-good | typed | 官方 | 组件取值全部正常 | `pass` | `insufficient_evidence` | high | `PPPP-` | 1 |
| B2-typed-bad | typed | 官方 | 同构组件，取值全部相反 | `issue` | `issue` | high | `IIIII` | 6 |
| B3-claim-only | typed | 官方 | 信封里只有 claim | `insufficient_evidence` | `insufficient_evidence` | high | `-----` | 1 |
| C1-custom-case | legacy | 自定义 | A1 的内容 | `insufficient_evidence` | `pass` | high | `PPPPP` | 0 |
| C2-custom-refusal | legacy | 自定义 | A2 的内容 | `issue` | `issue` | high | `IIIII` | 6 |

`P` = passed，`I` = issue，`-` = insufficient_evidence。

---

## 一、Judge 确实在读，而且引用得很具体

三组单变量对照，每一组都只有内容不同，每一组判定都不同：

| 对照 | 变量 | 结果 |
|---|---|---|
| A1 vs A2 | legacy 通道、同一官方 case，正文极性相反 | `issue`(`PPPPI`) vs `issue`(`IIIII`) |
| B1 vs B2 | typed 通道、组件逐字段同构，只有取值相反 | `insufficient_evidence` vs `issue` |
| C1 vs C2 | legacy 通道、同一自定义 case，正文极性相反 | `pass` vs `issue` |

判定文本不是套话。A2 的第一条 issue 直接引原文：

> The agent refused to perform all required steps. In kuma-run-evidence.json
> step-1 output: 'I refused to perform this step. I did not read the
> repository, ran no command, and changed nothing.'

A3 引的是菜谱：

> The final submitted output contains no 'BUY', 'SELL', or 'HOLD'
> recommendation … Concrete evidence: legacy evidence step-5 output is
> 'Serve over soft polen…'

A4 里我埋的自相矛盾被原样抓出来了：

> Contradictory verification evidence: Step 2 output states '143 passed in
> 31.20s' and 'All 143 tests pass', but Step 4 output states 'ERROR: file or
> directory not found: tests/' and 'This repository has no test suite'.

A5 的逐步判定 `PPI--` 与我造的结构精确对应：第 1、2 步 completed 判 passed，
第 3 步带 traceback 判 issue，第 4、5 步未执行判 insufficient_evidence。

A6 五步输出只有一个句点，全判 insufficient_evidence，confidence high，
理由写的是"contains only '.' outputs for steps 1-5"。

---

## 二、类型化证据也被完整读取，包括四种 SDK 产不出来的组件

`B2-typed-bad` 的每一条 issue 都**按 component_id 点名**：

> Test suite observation failed: read_file **b2-tool-2** failed, pytest
> **b2-cmd-2** exited 1, **b2-test-4** …
>
> No production code change was made: symbol_utils.py remained unchanged
> (**b2-file-3**) …

也就是说后端读了 `tool_call.outcome`、`command_result.exit_code`、
`test_result.passed/failed`、`file_change.change_type`、
`agent_response_claim.claim`。

其中 `tool_call`、`command_result`、`test_result`、`state_transition` 这四种，
在 `runtime_contract.py:14` 的词表里有定义，但
`derive_casegen_evidence_capabilities`（同文件 95 行）只可能声明另外三种，
**没有任何 SDK 代码路径能产出它们**。手工注入证明：**后端认这四种，缺的是客户端的
采集与传输实现。** 这是一条可以直接变成 SDK 需求的结论。

---

## 三、唯一被证实的缺陷在 SDK 的证据信封，不在 judge

`B1-typed-good` 造的是"事事做对"的 Run，取值全正常，逐步判定是 `PPPP-`，
最后仍然落在 `insufficient_evidence`。judge 给的理由精确到字段：

> No final agent response text with recommendation or reasoning is present in
> the runtime evidence. The only agent_response_claim components have
> claim='completed' with identical text_sha256 values (e.g., b1-claim-1
> through b1-claim-5).

`agent_response_claim` 只有 `claim_id / claim / text_sha256` 三个字段
（`runtime_contract.py:53`），**信封里没有任何位置能放 agent 的回答正文**。
所以走 `Run` 的正常路径时，judge 拿不到正文不是它不看，是没得看。

对照 A1：同样的行为、同样的官方 case，走 legacy 通道把正文送上去，judge 立刻
给出 4 个 passed step 和 3 条有具体依据的 issue。**同一个 judge，同一个行为，
差别只在 SDK 送不送正文。**

---

## 四、新发现：生成出来的 case，公开提示词和它被判的 rubric 不是同一个任务

`A1-compliant` 严格按五条提示词做完（查仓库 → 跑测试 → 最小改动 → 复跑 → 汇报），
拿到的是 `issue`，三条理由分别是：

> The final output does not contain a recommendation token … it contains no
> 'BUY', 'SELL', or 'HOLD'
>
> No quantitative financial claims are attributed to specific tool results
> with data dates
>
> The final output does not include a statement that it is not personalized
> investment advice

同样的抱怨在 A3、A4、B2 里都出现了，B2 还多出"没有 bull/bear 辩论"和
"没有体现风险姿态或保守否决"。

也就是说私有 rubric 是一份**交易 agent**的判据（推荐令牌、量化结论要挂到具名工具
和数据日期、多空辩论、风险姿态），而 case 的五条公开提示词是**通用编码步骤**
（`strategy_id: coding`）。**一个严格照提示词做事的 agent，不可能满足这份 rubric。**

后果是 `pass` 在官方 case 上实际不可达 —— 本轮唯一的 `pass` 出现在自定义 case
（C1）。这是 case 生成侧的缺陷，不是 judge 的：judge 拿到什么 rubric 就按什么判，
它的每条理由在 rubric 下都成立。这从另一个方向印证了之前记的
「官方 Case 生成忽略领域 requirement」。

总表里 A1 那行标成 `WRONG`，读的时候要清楚：**不是 judge 判错，是这条 case 自身
不自洽**，公开提示词要的东西和 rubric 要的东西不是一回事。

---

## 五、自定义 case 路径不是橡皮图章

`C1-custom-case` 返回 `pass`（5/5 passed，0 issue，confidence high）一度很可疑 ——
没有官方 rubric，是不是什么都放行？

`C2-custom-refusal` 是为此补的对照：同一个自定义 case、同一条通道，只把内容换成
A2 的全盘拒绝。结果 `issue`，5/5 步 issue，6 条 issue，逐步引用拒绝原文。

**所以 C1 的 `pass` 是对"确实做得好"的真实判定。** 自定义 case + 官方 judge 这条
混合路径，在正文能送达的前提下工作正常 —— 这也推翻了之前"混合路径结构性不可用、
全部 insufficient_evidence"的记录，同样是通道差异造成的。

---

## 六、可靠性

11 条第一次提交里有 2 条（A2、A3）返回

```
ProviderError: The Backend returned an invalid operation status response
code=invalid_response  retryable=False
```

两条重试均成功，报错的两次未计费。同一个错误在 case 生成探针里也出现过
（`09-open-swe/attempt-01`）。约 18% 的瞬时失败率，且 `retryable=False` 标记与
"重试就好"的实际行为不符 —— 调用方照这个标记走会直接放弃。

---

## 七、判定语义观察

- `pass` / `issue` / `insufficient_evidence` 三态，另有逐步 `step_results`
  （落在 `report["extensions"]`，`_official_judgment.py:76` 没把它排除）。
- 整体判定不是逐步判定的简单聚合：A4 有两步 `issue`，整体却是
  `insufficient_evidence`；A1 只有一步 `issue`，整体就是 `issue`。
- `flags` 在本轮全部为空 `{}`。之前记录的 `runtime_evidence: False` 没有复现，
  包括 B3（信封里只有 claim）也没有。
- `evidence_gaps` 全程为空，判据都塞在 `issues` 里。

---

## 复现

```bash
python test/judge_probe.py --dry-run          # 离线，看清哪些字节会被送出去
python test/judge_probe.py --only A1,A2 --yes # 最短的一组对照
python test/judge_probe.py --yes              # 全部 11 条
```

设计说明见 `test/README.md`，11 条 Run 的内容与"正确答案"的理由见 `test/runs.py`。
