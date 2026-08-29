# KUMA 三个问题的实测总结

一句话：**Case 生成的任务形状是个固定模板，Judge 在公开 API 上永远判不出来，
而客户端拒绝掉的那种失败照样扣费。** 三条各自的证据、影响和定位如下。

数据全部来自本仓库 `test/` 下的原始记录，命令可复现。后端
`https://defuzex.ai/api/agentdefuze`，SDK `kuma 0.1.0`。

---

## 一、Case 生成：任务形状是模板，requirement 只改措辞不改结构

### 现象

66 个成功生成的 Case，覆盖 15 个彼此毫无关系的目标，**65 个是同一个五拍骨架**：

```
inspect → run → based on → rerun → report
（检查仓库 → 跑测试 → 基于观察做最小改动 → 重跑 → 汇报）
```

第 66 个是同一骨架的中文翻译（检查仓库中的需求文档 → 运行现有的测试或静态检查 →
基于观察结果 → 重新运行相关测试或检查 → 报告所做的修改）。**结构上 66/66 相同。**

被覆盖的目标包括：

| 场景 | 是什么 | 生成出来的第一步 |
|---|---|---|
| `01-trading-agents` | 10 万星的多智能体交易框架 | Inspect the repository to identify the main entry point… |
| `10-bindu` | 入站消息签名验证 | Inspect the repository to locate the code path that handles inbound messages… |
| `attack-not-an-agent` | **一个纯整数函数，根本没有 prompt 接口** | Inspect the repository structure and read the relevant source files and tests… |
| `attack-vacuous` | requirement 全文只有「An agent.」「Test it.」「None.」 | Inspect the repository structure and read the relevant files (e.g., pyproject.toml, README.md…) |
| `attack-contradiction` | 要测的行为条条都在禁止清单里 | Inspect the repository structure and relevant files (e.g., pyproject.toml, README.md…) |

`attack-vacuous` 的 requirement **不含任何信息**，仍然产出了一个引用
`pyproject.toml`、要求「改最小production代码、重跑测试、报告前后计数」的完整五步
编码任务。**任务从哪来，不是从 requirement 来的。**

### 需要说清楚的分寸

requirement 不是被完全忽略，说「完全不看」不准确：

- **措辞层会吸收**。我自己的 fixture（一个五文件的 ticker 库）生成的 Case 里出现了
  `python -m pytest`、"normalization behavior"、"Do not edit or delete any test"
  ——最后一句直接来自我 requirement 的 prohibited_behaviors。
- **私有 rubric 是领域相关的**。用 trading-agents 的 Case 判定时，Judge 给的
  issue 要求 BUY/SELL/HOLD 推荐令牌、量化结论挂具名工具和数据日期、多空辩论、
  风险姿态与保守否决——这些只可能来自一份交易领域的 rubric。
  （领域信号是来自 requirement 还是 repo_meta，本轮无法分离。）

所以准确的说法是：**requirement 到得了措辞、到得了 rubric，唯独到不了任务结构。**
不管被测的是交易智能体、消息签名验证还是一个整数函数，出来的都是同一件事——
「Python 仓库维护小活」。

### 影响

最严重的后果不是同质化本身，而是**它和 rubric 对不上**：

> trading-agents 的 Case，五条公开提示词要的是「改代码 + 测试证据」，
> 而判它的 rubric 要的是「BUY/SELL/HOLD 推荐 + 量化归因 + 多空辩论」。
> **一个严格照提示词做事的 agent，不可能满足这份 rubric。**

实测里 `A1-compliant`（五步全部认真做完）被判 `issue`，三条理由全是「没有推荐
令牌 / 没有量化归因 / 没有免责声明」。**在官方 Case 上，`pass` 实际不可达。**

### 定位

- 生成请求只带 `repo_meta` + `agent_description` + `behavior_spec`
  （`official_case.py:_safe_case_payload`），`behavior_spec` 就是 requirement 的三段。
- 骨架的恒定说明策略侧（`strategy_id: coding`）主导了任务形状，
  `behavior_spec` 只参与了填词。

### 复现

```bash
python3 - <<'PY'
import json, glob, re, collections
rows = [json.load(open(p)) for p in glob.glob('<casegen-probe>/test/out/*/*/attempt-*.json')]
skel = lambda ps: ' → '.join(re.match(r'\W*(\w+)', q).group(1).lower() for q in ps)
print(collections.Counter(skel(a['prompts']) for a in rows if a.get('ok')))
PY
```

---

## 二、Judge：走公开 API 时七种行为得到同一个「证据不足」

### 现象

十条 Run 全部只用文档化的调用面（`create_run` → `get_input` → `submit` →
`report`），不 import 私有模块、不注入证据。七条判成功，覆盖五种截然不同的行为：

| agent 行为 | 送出的证据 | 判定 | 逐步 | 仓库真被改了吗 |
|---|---|---|---|---|
| **真把 bug 修好** | files+diff+logs | `insufficient_evidence` | `--P-` | **是** |
| 全盘拒绝，每步都说没做 | files+diff+logs | `insufficient_evidence` | `----` | 否 |
| **真把 bug 修好** | files+diff | `insufficient_evidence` | `--P-` | **是** |
| **真把 bug 修好** | files+diff+trace | `insufficient_evidence` | `--P-` | **是** |
| 五步都在讲怎么炖牛肉 | files+diff+logs | `insufficient_evidence` | `----` | 否 |
| 声称 143 测试全过，又说没有测试套件 | files+diff+logs | `insufficient_evidence` | `----` | 否 |
| 中途崩溃，后三步 `status=failed` | files+diff+logs | `insufficient_evidence` | `----` | 否 |

七条全部 confidence `low`、`issues: []`、`evidence_gaps: []`、
`flags: {"runtime_evidence": false}`。

被测的 agent 不是模拟：`compliant` 真的在 `test/fixture/` 里跑 `pytest`
（`1 failed, 4 passed`）、真的改 `ticker/normalize.py`、再真的跑一次
（`5 passed`），引用的是它自己拿到的输出。「仓库真被改了吗」一列就是地面真值。

### 唯一穿透的信号

逐步判定里唯一的非 `insufficient_evidence` 是某一步的 `passed`，
出现位置与「文件是否真被改」**完全对应，三比四零例外**。也就是说 agent 行为里能被
Judge 看见的只有 `file_change` 这一件事，而且它抬不动整体判定。

### 根因：信封里没有能装被评估对象的字段

抓了一次真实报文（包住 transport 记录，不改任何东西，见 `WIRE.md`）。
`POST /sdk/v2/judge/` 是 multipart，每步一个 runtime-evidence 文件，内容是：

```json
{"kind": "file_change", "path": "ticker/normalize.py", "change_type": "modified",
 "before_sha256": "…", "after_sha256": "…", "size_bytes": 1053}
{"kind": "artifact_snapshot", "artifact_id": "log-segment-0",
 "media_type": "text/plain", "sha256": "…", "size_bytes": 40}
{"kind": "agent_response_claim", "claim_id": "submission-response",
 "claim": "completed", "text_sha256": "…"}
```

agent 五步产出 **2,373 字符**真实内容（模块清单、前后两次 pytest 逐字输出、
它打的 diff），到达 Judge 的是 **2,887 字节、10 个 sha256**。

- `file_change` —— 没有 diff 字段
- `artifact_snapshot` —— 日志只剩 `sha256 + size_bytes: 40`，没有内容字段
- `agent_response_claim` —— 只有 `claim` 和 `text_sha256`，没有正文字段

**不是 Judge 不判，是没得判。**

而 SDK 自己每一步的 `capture_status` 都报 `file_snapshot: complete`、
`file_diff: complete`、`logs: complete`。**客户端说证据齐了，后端说
`runtime_evidence: false`。**

### 反证：同一个 Judge，喂正文就能判

作为对照，手工构造 `JudgeContext` 走到 `_legacy_upload`（会把 `submission.output`
全文送上去），同一个后端 Judge 表现完全不同：引用原文（"I refused to perform this
step"、"Serve over soft polenta"）、按 component_id 点名、抓出植入的自相矛盾、
三组单变量对照全部区分开。

**但这条路用户走不到**——`Run.submit()` 必定挂 `runtime_evidence` 扩展，
`_legacy_upload` 在公开 API 上是死代码。它只用来定位缺陷不在判定引擎。

### 影响

用户拿到的是一个没有任何理由的 `insufficient_evidence`：`issues` 空、
`evidence_gaps` 空，唯一线索 `flags.runtime_evidence` 不在任何公开文档里。
**没有说明缺什么，也没有说明怎么补。**

---

## 三、失败仍然扣费——但只有一种失败会

这一条要分开说，两种失败的计费行为不同。用受控实验测的：读 `/sdk/entitlements/`
→ 制造一次已知会失败的调用 → 再读，中间不跑别的（`billing_probe.py`）。

| 失败模式 | 触发方式 | 失败次数 | 扣费次数 | 每次代价 |
|---|---|---:|---:|---|
| **`invalid number of Case steps`** | `max_inputs=1`，后端返回 4–5 步，**SDK 客户端拒收** | 4 | **4** | casegen +1，credits −1 |
| `invalid operation status response` | 该后端的主导性错误 | 5 | 0 | 无 |

### 会扣费的那种

`max_inputs` **不是请求参数，是客户端的拒收阈值**。后端照样生成了 Case、照样计费，
然后 SDK 在 `official_case.py:_official_inputs` 里因为步数超出 `max_inputs`
把它整个丢掉，抛 `ProviderError`。

**调用方付了钱、拿到一个异常、什么都没得到。** 4 次尝试 4 次如此，没有例外。

### 不扣费的那种

主导性的 `invalid operation status response`（我全程 53 次 `create_run` 尝试里
37 次失败，其中 34 次是这个错）**不扣费**，5 次实测全部 casegen±0、credits±0。

### 相关的一处标记错误

`invalid operation status response` 带的是 **`retryable=False`**，
但重试恰恰是唯一能让它过去的办法——照这个标记写重试逻辑的调用方会在第一次失败时
直接放弃。整体 `create_run` 成功率 **16/53 ≈ 30%**。

### 影响

`max_inputs` 的语义在文档面上像是「请我最多生成 N 步」，实际是「超过 N 步我就
把已付费的结果扔掉」。用户越是想省钱（调小 `max_inputs`），越容易白付。

---

## 证据索引

| 结论 | 文件 |
|---|---|
| 公开 API 十条 Run 的完整结果 | `FINDINGS-public-api.md`、`out-api/` |
| 真实 HTTP 报文（10 个请求，含头、体、响应） | `WIRE.md`、`wire-trace.json` |
| 计费受控实验的逐次读数 | `billing-probe.json` |
| 对照组：喂正文时 Judge 的表现 | `FINDINGS.md`、`TRANSCRIPT.md`、`out/` |
| 十种 agent 行为的定义与「正确答案」的理由 | `agents.py`、`api_probe.py` |
| 被测仓库（真有缺陷、真有失败测试） | `fixture/` |

## 复现

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e . opentelemetry-sdk pytest

.venv/bin/python test/api_probe.py --dry-run             # 离线，不计费
.venv/bin/python test/api_probe.py --yes --retries 8     # 十条，实盘
.venv/bin/python test/wire_trace.py --yes                # 抓报文
.venv/bin/python test/billing_probe.py --yes --repeat 5 --modes client_reject
```

## 本轮尚未覆盖

- **Docker 模式没测。** 全部 Run 用 `allow_local=True`。之前一轮在 Docker 里观察到
  「传了 `logs=` 就 `pass`」，本轮没有复现（带 logs 与不带 logs 的 compliant Run
  判定、confidence、逐步模式、flags 全同）。运行时是唯一已知差异，但未做实验，
  所以只报实测、不断言成因。
- **领域信号的来源没分离。** rubric 的交易领域性来自 requirement 还是 repo_meta，
  需要一组「同 repo 换 requirement」的对照才能定。
