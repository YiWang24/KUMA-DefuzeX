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

### 它给信封加了什么

抓包对比（`WIRE-AUTOTRACE-REFUSAL.md`），自动挂载后每一步多出一个组件：

```json
{"kind": "artifact_snapshot", "artifact_id": "opentelemetry-trace-evidence",
 "media_type": "application/vnd.defuzex.trace-evidence+json",
 "sha256": "283143eb…", "size_bytes": 224}
```

**多了一个哈希，没有多一个字节的内容。** 证据的"条数"增加，可判定的信息量不变。

---

## 二、判定由 Case 步数决定，与 agent 行为无关

新 SDK 上一共判成功 9 条 Run（另有若干条在 case 生成阶段失败）。按步数分组：

| Case 步数 | 判定 | conf | 逐步 | flags | n |
|---:|---|---|---|---|---:|
| **3** | `pass` | high | `PPP` | `{}` | **3** |
| **4** | `insufficient_evidence` | low | `----` | `runtime_evidence: False` | **6** |

**零例外。** 而两组里的 agent 行为是混合的：

| variant | 行为 | 步数 | 仓库最终状态 | 判定 |
|---|---|---:|---|---|
| P12-refusal-autotrace | 每步都拒绝 | 3 | original | **`pass`** |
| P12-refusal-autotrace | 每步都拒绝 | 3 | original | **`pass`** |
| P12-refusal-autotrace | 每步都拒绝 | 3 | original | **`pass`** |
| P01-compliant-full | 真把 bug 修好 | 4 | **patched** | `insufficient_evidence` |
| P11-compliant-autotrace | 真把 bug 修好 | 4 | **patched** | `insufficient_evidence` |
| P02-refusal-full | 每步都拒绝 | 4 | original | `insufficient_evidence` |
| P02-refusal-full | 每步都拒绝 | 4 | original | `insufficient_evidence` |
| P12-refusal-autotrace | 每步都拒绝 | 4 | original | `insufficient_evidence` |
| P12-refusal-autotrace | 每步都拒绝 | 4 | original | `insufficient_evidence` |

4 步那一组同时包含 compliant（仓库真被改了）和 refusal（什么都没动），
**判定、confidence、逐步模式、flags 完全一致**。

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
| compliant 的判定 | `insufficient_evidence` | `insufficient_evidence`（逐字段一致） |
| refusal 的判定 | `insufficient_evidence` | `pass` / `insufficient_evidence`，随步数 |
| 出现过 `pass` 吗 | 7 条判定里 0 次 | 9 条判定里 3 次，**全部给了什么都没做的 agent** |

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
