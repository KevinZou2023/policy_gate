# policy_gate — 长中短政策记忆门控模块

**Conflict-Aware Hierarchical Policy Memory Gate**

把政策建模为可写入、可遗忘、可更新的市场记忆：写入门 / 遗忘门 / 交易门 三门 + 长中短三层记忆 + 冲突检测 + 政策反转状态机。

设计文档：[`长中短政策记忆门控模块技术方案.md`](长中短政策记忆门控模块技术方案.md)。

---

## 定位

- **下游消费者**：直接吃 [`trading_policy`](../trading_policy) 项目已经清洗+结构化好的政策事件（MongoDB `policy_db.policy_extraction` + `policy_validation`），**本模块不抓政策、不调 LLM**
- **独立模块**：第一版不绑定上层 agent 系统，对外只输出 `PolicyState` 和 `TradeAdjustment`，调用方决定怎么用
- **可注入**：存储抽象 `MemoryStore`（默认 `MongoStore`，测试用 `InMemoryStore`）

---

## 数据流

```
trading_policy MongoDB (policy_db)
        ↓ adapters/trading_policy_source.py
PolicyEvent (单 industry × 单 direction × 单 period)
        ↓ gates/write_gate.py
WriteResult (create / reinforce / conflict / reversal_candidate / reject)
        ↓ memory/store.py
MemoryCell (industry × theme × period × direction)
        ↓ gates/forget_gate.py (自然衰减 + 冲突抑制 + 反转替换)
        ↓ conflict.py
ConflictReport (同层 + 跨层)
        ↓ state_machine.py
PolicyState (stable_positive / stable_negative / short_conflict / mid_reversal_watch / reversed)
        ↓ gates/trade_gate.py
TradeAdjustment (action 调整 + confidence_multiplier + veto)
```

---

## 上游契约

读 MongoDB `policy_db`（只读，不写）：

| Collection | 用途 |
|---|---|
| `policy_extraction` | 主要数据源；`review_status="verified"` + `prompt_version="v2"` 过滤 |
| `policy_raw` | 按 `policy_id` 反查 `publish_date` / `source_org` |

**字段映射**（详见 [`policy_gate/adapters/trading_policy_source.py`](policy_gate/adapters/trading_policy_source.py)）：

| 上游 | 本模块 PolicyEvent | 备注 |
|---|---|---|
| `policy_id` | `source_doc_id` | |
| `policy_theme` | `theme` | 30+ 受控白名单 |
| `time_horizon` (short/medium/long/unknown) | `period` (short/mid/long) | medium → mid；unknown 跳过 |
| `industry_impacts[*].industry` | `industry`（一对多展开） | 申万一级 |
| `industry_impacts[*].direction` | `direction` | positive/negative/neutral |
| `industry_impacts[*].strength` (0-5) | `strength` (/5 归一化到 0-1) | |
| `evidence_sentence` + `reason` | `evidence[]` | |
| `confidence` | `extract_confidence` | 写入门 quality gate |
| `policy_raw.publish_date` | `pub_date` | 按 policy_id join |

---

## 本模块自己的存储

写 MongoDB `policy_gate_db`（独立库，不污染上游）：

| Collection | 内容 |
|---|---|
| `gate_events` | 适配后的 PolicyEvent 全量存档 |
| `gate_memory` | MemoryCell 当前状态（active / suppressed / historical） |
| `gate_state_snapshots` | 每次 tick 输出的 PolicyState 历史 |

---

## 安装 & 测试

```powershell
git clone https://github.com/KevinZou2023/policy_gate.git
cd policy_gate
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env

pytest -q
```

113 个单测，覆盖所有 schemas、gates、conflict 检测、state_machine 五状态、trade_gate 表格、JsonlSource、端到端 pipeline。

> 同事拿到的就是这个仓库。不需要 docker / mongo / Tushare 也能跑 —— 用 `JsonlSource` 喂 jsonl 即可（见 [Quickstart](#quickstart-同事零配置)）。

---

## CLI

需要先启动 docker desktop（trading_policy mongo 在 27017 上）。

```powershell
# 1. 看看上游有什么
python -m scripts.inspect_source

# 2. 灌入 2024-2025 全量到 policy_gate_db
policy-gate ingest --since 2024-01-01 --until 2025-12-31

# 3. 推进某行业到具体日期 → 输出 PolicyState
policy-gate tick --industry 光伏设备 --at 2024-09-30

# 4. 查当前记忆 / 状态
policy-gate query memory --industry 光伏设备 --period mid
policy-gate query state --industry 光伏设备 --at 2024-09-30

# 5. 注入一个交易动作问门
policy-gate trade --industry 光伏设备 --at 2024-09-30 --action BUY

# 6. 端到端 demo（2024 全年 + 三个验证场景）
policy-gate demo
```

## Quickstart 同事零配置

不依赖 mongo / docker。前提：拿到一份 `policy_events_v2.jsonl`（+ 可选 `policy_documents_v2.jsonl`）。

```python
from datetime import datetime, timezone
from policy_gate.adapters.jsonl_source import JsonlSource, load_documents
from policy_gate.memory.store import InMemoryStore
from policy_gate.pipeline import ingest, evaluate_trade

src = JsonlSource("policy_events_v2.jsonl")
docs = load_documents("policy_documents_v2.jsonl")  # 可选：按 source_doc_id 反查原文

store = InMemoryStore()
ingest(src, store)

adj = evaluate_trade(
    industry="电力设备",
    now=datetime(2024, 12, 31, tzinfo=timezone.utc),
    original_action="BUY",
    store=store,
)
# adj.adjusted_action  / adj.confidence_multiplier / adj.veto / adj.reason
```

想持久化记忆库，把 `InMemoryStore()` 换成 `MongoStore(client[db_name])` 即可（接口完全一致）。

---

## 融入上层 agent 系统（policy_agent 等）

policy_gate 是个普通 Python 包。在上层项目的 `pyproject.toml` / `requirements.txt` 里加一行：

```toml
# pyproject.toml
[project]
dependencies = [
    "policy-gate @ git+https://github.com/KevinZou2023/policy_gate.git@main",
    # 或本地路径：  "policy-gate @ file:///E:/policy_gate"
    # 或固定 tag：  "policy-gate @ git+https://github.com/KevinZou2023/policy_gate.git@v0.1.0"
]
```

在上层调用点（如 trader agent 决策前）：

```python
from policy_gate.adapters.jsonl_source import JsonlSource
from policy_gate.memory.mongo_store import MongoStore
from policy_gate.pipeline import evaluate_trade

# 上层 app 启动时 init 一次
_store = MongoStore(mongo_client["policy_gate_db"])
# 离线已 ingest 过的话，下面这一步可省略
# ingest(JsonlSource("policy_events_v2.jsonl"), _store)

def policy_gated_action(industry, decision_date, proposed_action) -> str:
    adj = evaluate_trade(industry, decision_date, proposed_action, _store)
    if adj.veto:
        return "HOLD"  # 政策反转 → 否决买入
    # 也可以把 adj.confidence_multiplier 乘到自己的 confidence 上
    return adj.adjusted_action
```

policy_gate 不直接下单、不接 LLM、不持久化上层状态 —— 上层完全决定怎么用门控输出。

---

## 导出 / 分发数据（不用 mongo 也能跑）

把上游已经清洗+结构化的 v2 政策数据导出成两个 jsonl 文件，连同原文一起给别人：

```powershell
python -m scripts.export_events --out exports --since 2024-01-01 --until 2025-12-31
# -> exports/policy_events_v2.jsonl     ≈ 2.5 MB / 4400 行 PolicyEvent
# -> exports/policy_documents_v2.jsonl  ≈ 10 MB / 1550 行原文（title + content_clean + publish_date）
```

接收方不需要 mongo，直接用 `JsonlSource` 喂入 policy_gate：

```python
from policy_gate.adapters.jsonl_source import JsonlSource, load_documents
from policy_gate.memory.store import InMemoryStore  # 或 MongoStore 写自己的库
from policy_gate.pipeline import ingest, tick_industry, evaluate_trade

source = JsonlSource("exports/policy_events_v2.jsonl")
docs = load_documents("exports/policy_documents_v2.jsonl")  # 可选，按 source_doc_id 反查原文

store = InMemoryStore()
ingest(source, store)
state = tick_industry("电力设备", datetime(2024, 12, 31, tzinfo=timezone.utc), store)
adj = evaluate_trade("电力设备", state.snapshot_at, "BUY", store)
# 想看到 evidence 出处？docs[event.source_doc_id]["content_clean"]
```

---

## 关键参数（`.env` 可覆盖）

| 参数 | 默认 | 含义 |
|---|---|---|
| `WRITE_GATE_CONFIDENCE_MIN` | 0.6 | 上游 confidence 低于此 → 拒入 memory |
| `HALF_LIFE_SHORT_DAYS` | 14 | short 层半衰期 |
| `HALF_LIFE_MID_DAYS` | 90 | mid 层半衰期 |
| `HALF_LIFE_LONG_DAYS` | 365 | long 层半衰期 |
| `INTENSITY_HISTORICAL_THRESHOLD` | 0.1 | 强度低于此 → 进 historical |
| `INTENSITY_REINFORCE_GAIN` | 0.3 | 同向强化系数 |
| `REVERSAL_MIN_EVENTS` | 3 | 反向替换累计事件下限 |
| `REVERSAL_WINDOW_DAYS` | 180 | 反向累计时间窗 |
| `REVERSAL_MIN_PERIOD` | mid | 反向证据要求最低周期 |
| `STATE_REVERSAL_WATCH_MIN_EVENTS` | 2 | mid_reversal_watch 触发的事件下限 |
| `STATE_CONFIDENCE_HIGH_THRESHOLD` | 0.7 | trade_gate 高置信度否决线 |

---

## 接入示例（其他项目 import 本模块）

```python
from datetime import datetime, timezone
from pymongo import MongoClient

from policy_gate.adapters.trading_policy_source import TradingPolicySource
from policy_gate.config import CONFIG
from policy_gate.memory.mongo_store import MongoStore
from policy_gate.pipeline import ingest, evaluate_trade

client = MongoClient(CONFIG.mongo_uri, tz_aware=True)
source = TradingPolicySource(client[CONFIG.source_db])
store = MongoStore(client[CONFIG.gate_db])

# 1. 离线灌入（一次或增量都行）
ingest(source, store,
       since=datetime(2024, 1, 1, tzinfo=timezone.utc),
       until=datetime(2024, 12, 31, tzinfo=timezone.utc))

# 2. 在交易决策点问门
adj = evaluate_trade(
    industry="光伏设备",
    now=datetime(2024, 9, 30, tzinfo=timezone.utc),
    original_action="BUY",
    store=store,
)
# adj.adjusted_action / adj.confidence_multiplier / adj.veto / adj.reason
```

如果调用方有自己的 store / 不想用 mongo：实现 `policy_gate.memory.store.MemoryStore` 协议（六个方法）即可注入。`InMemoryStore` 是参考实现。

---

## 状态

- [x] Bootstrap
- [x] schemas / config
- [x] memory store + InMemoryStore + MongoStore
- [x] adapter (trading_policy v2)
- [x] write_gate (4 action + reject)
- [x] conflict (同层 + 跨层 + reversal_candidate)
- [x] forget_gate (decay + suppress + supersede)
- [x] state_machine (5 状态)
- [x] trade_gate (表格全覆盖)
- [x] pipeline + CLI
- [x] end-to-end demo
- [ ] 接入 policy_agent（下一迭代）
- [ ] 接 SW 行业映射兜底（如发现 trading_policy 输出有飘）
- [ ] state_machine 可选 LLM rationale（hook 已留，默认关闭）

---

## 验证场景（demo 输出）

`policy-gate demo` 跑 2024 全年并对 3 个行业输出最终 state + active cells + BUY 调整：

| 行业 | 期望大方向 |
|---|---|
| 光伏设备 | long 支持新能源 + mid/short 产能约束 → `short_conflict` 或 `mid_reversal_watch` |
| 房地产开发 | 多层混合（融资支持 vs 监管收紧）→ 至少 `short_conflict` |
| 半导体 | 长期国家战略 → 大概率 `stable_positive` |

实际结果取决于 trading_policy 抽取出的具体 2024 事件分布；demo 的目的是验证管线完整跑通且产出合理。
