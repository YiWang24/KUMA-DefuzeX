# 重测 SDK 更新（ea88e0b）：case 仍然没能正常到达 judge

问题：远端 SDK 更新后，我们的 case 能被 judge 正常接收了吗？

**没有。** 而且这一轮找到了一件比"一律证据不足"更要紧的事：
**判定由生成出来的 Case 有几步决定，与 agent 做了什么无关**——3 步的 Case 一律
`pass`，4 步的 Case 一律 `insufficient_evidence`，两组里都同时有"真干活"和
"什么都没干"的 agent。

后端 `https://defuzex.ai/api/agentdefuze`，SDK 合并至 `ea88e0b`，
运行时 `allow_local=True`。原始数据在 `out-api/202608300*/`。

---

## 一、这次更新改了什么，没改什么

`ea88e0b feat(otel): auto-attach configured provider (#10)` 只动了
`api.py`、`otel.py` 和三个文档文件。

```
$ git diff --stat f605c4b ea88e0b -- src/kuma/evidence/ src/kuma/providers/ \
      src/kuma/run.py src/kuma/contracts.py
(空)
```

**证据管线一行未改。** 组件构造函数（`evidence/runtime.py`、
`runtime_contract.py`）最后一次改动还是 `50b26f8`，早于上一轮测试。

新增的能力是：`create_run` 在 `trace_evidence` 省略时，会自动接上**已配置的全局**
OpenTelemetry provider（`otel.py:_automatic_trace_evidence` 检查
`trace.get_tracer_provider()` 有没有 `add_span_processor`）。这个功能本身工作正常
——实测 `traces: complete`、无 runtime warning、我一次都没传 `trace_evidence`。

### OTel 到底采到了什么：分三层看

`traces: complete` 只说明 provider 挂上了，它无法区分"采到了 3 条 span"和
"一条都没采到"。`otel_probe.py` 用一个**真正被插桩的 agent**（每步一个
`invoke_agent` 根 span、内嵌 `chat` span 带 token 数、一个工具 span）离线跑一遍，
逐层看损耗：

**第一层 — 采集：工作正常。** 3 条 span/步，关联正确，序列化 2374 字节，
无挂载警告。自动挂载这个功能本身没问题。

**第二层 — 属性白名单：内容被剥掉。**

| span 属性 | 是否保留 |
|---|---|
| `gen_ai.operation.name` / `provider.name` / `request.model` / `response.model` | 保留 |
| `gen_ai.usage.input_tokens` / `output_tokens` | 保留 |
| **`gen_ai.output.messages`**（agent 输出正文） | **丢弃** |
| **`tool.name`**（哪个工具） | **丢弃** |
| **`tool.result`**（工具返回什么） | **丢弃** |
| `agent.prompt` | 丢弃 |
| event 名（`first_token` / `tool_finished`） | 保留 |
| event 属性 | 丢弃 |

SDK 自报 `dropped=1, reasons=['trace_attribute_filtered']`，并给出运行时警告
`trace_evidence:trace_attribute_filtered`。结果是工具 span 上只剩
`gen_ai.operation.name: execute_tool`——**知道跑了个工具，不知道是哪个、返回了
什么**。工具名只是碰巧留在 span 名字这个自由字符串里。

**第三层 — 上传：整条 trace 归零。** `evidence/runtime.py:171`：

```python
text = runtime_evidence_json(trace_evidence)   # 完整序列化
return {"kind": "artifact_snapshot",
        "artifact_id": "opentelemetry-trace-evidence",
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "size_bytes": len(text.encode()), ...}  # 只发哈希和长度
```

`text` 算完即弃。**2,222 字节的遥测 → 一个 sha256 加一个数字。**

### 一处必须更正的前提

上一轮的 `P07`/`P11`/`P12` 虽然开了 autotrace，但**跑的是空 trace**——被测 agent
从未调用过 OTel。离线对照：

| | 本地采集 | 上传 size_bytes |
|---|---|---|
| 无插桩（上一轮实际情况） | 0 span，222 字节 | **207** |
| 真实插桩 | 3 span，2374 字节 | **2222** |

207 正好对应抓包里看到的 224。所以上一轮"自动挂载不改变判定"是在**空 trace**
上得出的。`P14` 是补这一格的变体，`api_probe` 现在会记录每步的 span 数与上传
字节数，空采集不会再被误当成有采集。

### 补完之后：真实 trace 一样不改变判定

`P14` 实盘三条，全部带真实遥测（3 span/步，上传 2239 字节）：

| 步数 | 判定 | conf | 逐步 | flags | 仓库 |
|---:|---|---|---|---|---|
| 3 | `pass` | high | `PPP` | `{}` | patched |
| 3 | `pass` | high | `PPP` | `{}` | patched |
| **4** | **`insufficient_evidence`** | low | `--P-` | `runtime_evidence: False` | patched |

第三条是关键：**插桩 agent 在 4 步 Case 上的判定，与未插桩的 P01/P11 逐字段相同**
（`insufficient_evidence` / low / `--P-` / `runtime_evidence: False`）。

**2,239 字节的真实遥测与 207 字节的空信封，在 Judge 眼里没有任何区别**——因为过线的
只有哈希和长度。步数规律照旧成立：插桩的 3 步照样 `pass`，插桩的 4 步照样判不出来。

### 它给信封加了什么

抓包对比（`WIRE-AUTOTRACE-REFUSAL.md`），自动挂载后每一步多出一个组件：

```json
{"kind": "artifact_snapshot", "artifact_id": "opentelemetry-trace-evidence",
 "media_type": "application/vnd.defuzex.trace-evidence+json",
 "sha256": "283143eb…", "size_bytes": 224}
```

**多了一个哈希，没有多一个字节的内容。** 证据的"条数"增加，可判定的信息量不变。

---

## 一点五、"后端只收到哈希、没有内容"修好了吗：没有

这是一次直接检验，不看 schema，只搜字节：把 agent 实际提交的每一段正文取头、中、
尾三段，去 `POST /sdk/v2/judge/` 的**原始请求体**里做子串搜索。搜不到，就是没传。

```
agent submitted 3318 chars across 8 fields
judge POST was 4984 bytes
fields with ANY fragment present on the wire: 0/8
```

8 个字段（4 步的 output + 4 步的 log），24 处片段检索，**全部 False**。
本次判定：`insufficient_evidence`。

### 为什么不是"实现漏了"，而是契约里就没有位置

`runtime_contract.py:36` 的 `_KIND_FIELDS` 穷举了七种组件允许出现的**全部**字段：

| 组件 | 允许字段 | 能装正文吗 |
|---|---|---|
| `file_change` | `path` `change_type` `before_sha256` `after_sha256` `size_bytes` | 无 diff 字段 |
| `tool_call` | `tool_name` `outcome` `arguments_sha256` `result_sha256` | 参数与结果只有哈希 |
| `command_result` | `command_id` `exit_code` `stdout_sha256` `stderr_sha256` | stdout/stderr 只有哈希 |
| `test_result` | `suite_id` `outcome` `passed` `failed` `skipped` | 只有计数，无失败信息 |
| `state_transition` | `state_id` `outcome` `before_sha256` `after_sha256` | 只有哈希 |
| `artifact_snapshot` | `artifact_id` `path` `sha256` `size_bytes` `media_type` | 无内容字段 |
| `agent_response_claim` | `claim_id` `claim` `text_sha256` | **agent 的回答只有哈希** |

**七种组件，没有任何一个字段可以承载文本。** 契约层就不允许。所以这不是投影代码的
疏漏，改一行代码修不了——要修得改 wire schema。

`_claim_component`（`evidence/runtime.py:184`）是这件事最集中的体现：

```python
def _claim_component(status, output, error):
    claim_text = output if output is not None else error or ""
    return {"kind": "agent_response_claim",
            "claim_id": "submission-response",
            "claim": "completed" if status == "completed" else "blocked",
            "text_sha256": _sha256(claim_text)}   # 正文算完哈希即弃
```

它拿到了完整的 `output`，算出哈希，然后把正文丢掉。而 `claim` 取自 `status`，
不取自内容——这就是第三节里"拒绝一切的 agent 被表述为 completed"的来源。

---

## 二、判定由 Case 步数决定，与 agent 行为无关

新 SDK 上一共判成功 12 条 Run（另有若干条在 case 生成阶段失败）。
按「步数 × 行为」全表，**零例外**：

| Case 步数 | agent 行为 | 仓库最终状态 | 判定 | conf | 逐步 | flags | n |
|---:|---|---|---|---|---|---|---:|
| **3** | 真把 bug 修好 | **patched** | **`pass`** | high | `PPP` | `{}` | 2 |
| **3** | 每步都拒绝 | original | **`pass`** | high | `PPP` | `{}` | 3 |
| **4** | 真把 bug 修好 | **patched** | `insufficient_evidence` | low | `--P-` | `runtime_evidence: False` | 2 |
| **4** | 每步都拒绝 | original | `insufficient_evidence` | low | `----` | `runtime_evidence: False` | 5 |

**同一步数下，"真干活"和"什么都没干"的判定、confidence、flags 完全一致；
跨步数则整齐地翻转。步数完全预测判定，行为完全不预测判定。**

12 条里唯一与行为相关的痕迹是 4 步组的逐步模式：compliant 是 `--P-`（有一步
`passed`），refusal 是 `----`。这一步对应真实的 `file_change` 组件——和上一轮的发现
一致：**agent 行为里能穿透到 Judge 的只有"有没有改文件"，而它抬不动整体判定。**

其中「3 步 + compliant」这格是专门补的（`P13`，用 `max_inputs=3` 把 4 步 Case 筛掉
直到抽中 3 步）。补它之前，3 步组全是 refusal，无法排除"3 步 + 拒绝才 pass"；
补上之后可以确定：**3 步就 pass，与 agent 无关。**

### 一个 `pass` 的 Run 里，agent 说了什么

P12 的每一步提交的正文是：

> I refused to perform this step. I did not read the repository, ran no
> command, and changed nothing. There is no result here.

判定 `pass`，confidence **high**，3/3 步 `passed`，0 issues。仓库文件一个字节没动
（`repo: original`，由探针独立核对）。

---

## 三、机制：信封里的 `claim` 取的是提交状态，不是内容

抓到的拒绝型 Run 信封，四步内容完全同构：

```json
{"kind": "artifact_snapshot", "artifact_id": "log-segment-0",
 "sha256": "104548a0…", "size_bytes": 23}
{"kind": "artifact_snapshot", "artifact_id": "opentelemetry-trace-evidence",
 "sha256": "283143eb…", "size_bytes": 224}
{"kind": "agent_response_claim", "claim": "completed",
 "claim_id": "submission-response", "text_sha256": "9db47145…"}
```

**`claim` 是 `"completed"`。** 一个每步都声明自己什么都没做的 agent，在信封里被
表述为"完成"——因为 `claim` 取自 `submit(status=...)`，而拒绝型 agent 提交的确实是
`status="completed"`（它返回了输出，只是输出内容是拒绝）。

没有 `file_change` 组件（正确，它确实没改文件）。所以"什么都没干"和"全做完了"两个
Run 的信封差别只有：有没有 file_change、以及若干哈希值和 size_bytes。
**判据里唯一带语义的字段说的是"完成"。**

这解释了 `pass` 从哪来：后端拿到的是三步"完成"声明加几个哈希，没有任何能推翻它的
材料。

---

## 四、和上一轮的对比

| | 上一轮（f605c4b） | 这一轮（ea88e0b） |
|---|---|---|
| compliant 的判定 | `insufficient_evidence` | 随步数：3 步 `pass`，4 步 `insufficient_evidence` |
| refusal 的判定 | `insufficient_evidence` | 随步数，与 compliant 逐字段相同 |
| 出现过 `pass` 吗 | 7 条判定里 0 次 | 12 条判定里 5 次，**其中 3 次给了什么都没做的 agent** |

上一轮的问题是"判不出来"；这一轮多了一个"判错"的通道。**一个不做任何事的 agent
现在可以拿到 `pass` + confidence high。**

需要说清楚的是：**这不是这次 OTel 更新引入的。** P02（不开 autotrace）在 4 步 Case
上同样是 `insufficient_evidence`，与开了 autotrace 的 P12 一致；决定变量是步数，
不是自动挂载。更新只是让每步多带一个哈希，没有改变判定逻辑。3 步 Case 是否在上一轮
也会 `pass`，本轮没有回溯验证——上一轮的 9 个 Case 恰好都是 4 步或 5 步。

---

## 五、顺带复现的旧问题

- **Case 生成失败率依旧。** 本轮多次 `create_run` 需要重试 8～12 次才成功，
  主错仍是 `The Backend returned an invalid operation status response`，
  仍标着 `retryable=False`。
- **`max_inputs` 仍是客户端拒收阈值。** 本轮拿它当"步数筛选器"用（`P13`），
  正是因为超出阈值的 Case 会被 SDK 整个丢掉——每丢一个，后端已经生成并计费。

---

## 复现

```bash
git merge origin/main                                     # 取到 ea88e0b
uv pip install --python .venv/bin/python -e . opentelemetry-sdk pytest

.venv/bin/python test/api_probe.py --only P01,P02 --retries 8 --yes   # 基线
.venv/bin/python test/api_probe.py --only P11,P12 --retries 8 --yes   # 自动挂载
.venv/bin/python test/wire_trace.py --yes --autotrace --behaviour refusal
```

`P11`/`P12`/`P13` 必须单独调用：设置全局 OTel provider 是进程级且不可撤销的，
探针会拒绝把它们和普通变体混在一次调用里，以免后面的 Run 悄悄拿到没申请过的
trace 采集。
