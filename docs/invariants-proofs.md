# 不变量形式化验证与反例档案

本文是 `pipeline/tests/test_invariants_formal.py` 的规格说明：把实现里的代数、几何、
舍入与分区判定写成可判定的数学命题，用 Z3 SMT 或有限域穷举证明；同时把 Phase 1
发现的 14 类反例固化成"修好之后必须成立"的可执行断言。

- 适用代码：`pipeline/jworld/` 与 `web/js/`（当前 HEAD）。
- 验证入口：`cd pipeline && PYTHONPATH=. .venv/bin/pytest tests/test_invariants_formal.py -v`
- 当前结果：34 项 = **34 passed, 0 xfailed, 0 failed**，约 0.9 s（A1–A10 与 A14 全部 11 项代码反例已修复并从 `xfail` 提升为常绿正式断言；A11–A13 固化真实契约）。
- 全部断言零网络、零 LLM、零文件写入；Node 部分只拉起一次 `node --input-type=module`。

记号约定：`𝔹 = {⊤, ⊥}`，`ℝ` 为实数，`ℕ` 为非负整数；`⌊·⌋` 为向下取整，
`clamp(x,lo,hi) = max(lo, min(hi,x))`；`J(A,B) = |A∩B| / |A∪B|` 为 Jaccard 系数。

---

## 1. 形式化验证清单（B1–B15）

| # | 不变量 | 方法 | 测试函数 | 代码位置 |
|---|---|---|---|---|
| B1 | SMT 内核：汇率代数、矩形对称、裁剪可靠性、最大余数、状态/紧急度分区 | Z3 SMT（6 条定理） | `test_z3_*`（6 个） | 见 1.1 |
| B2 | `close` 口径的收盘时刻永不在未来 | 有限域穷举（17 时区 × 9 日期 × 24 h × 2 个分钟点 × 4 种 trade_date） | `test_b2_exchange_session_close_never_future` | `layers/basis.py:11-66` |
| B3 | DST 切换日的美东发布时刻黄金向量 | 定点向量 | `test_b3_dst_transition_golden_vectors` | `calendar_live.py:68,375`；`layers/fed_rates.py:53` |
| B4 | 点阵图中位数 = 展开多重集的中位数 | 穷举 4 利率 × 计数 0–3（255 例） | `test_b4_exact_median_matches_expanded_multiset` | `layers/fed_dotplot.py:53-61` |
| B5 | `compute_heat` 对信源数/篇数单调不减、对年龄单调不增 | 结构证明 + 网格穷举 | `test_b5_compute_heat_monotonicity` | `stories/rank.py:68-77` |
| B6 | 同版次 `apply_staleness_decay` 幂等 | 结构证明（算子不动点） | `test_b6_staleness_decay_same_edition_idempotent` | `stories/rank.py:101-134` |
| B7 | 关联图端点/自环/无向重复/枚举/长度不变量，重编号后保持 | 结构证明 + 穷举样例 | `test_b7_filter_links_graph_invariants` | `stories/synthesize.py:145-169`；`stories/rank.py:424-442` |
| B8 | 新旧版次排序键 `am=7, pm=17, 00..23` 在 Python 与 JS 一致 | 双实现对照 | `test_b8_mixed_edition_sort_key_chronology` | `edition.py:24-36`；`web/js/util.js:201,269` |
| B9 | 二元组 Jaccard 对称、值域 `[0,1]`、定义式与子集单调性 | 穷举 19³ 组字符串 | `test_b9_bigram_jaccard_symmetry_range_and_monotonicity` | `edition.py:110-120` |
| B10 | `severity_of` 全域三值；单字「核」不触发 urgent | 穷举 8 种 cat（含缺省）× 12 档 imp × 6 标题（576 例） | `test_b10_severity_totality_and_nuclear_negative_cases` | `validation/normalizers.py:24-86` |
| B11 | 热度趋势可比性闸：Jaccard ≥ 0.5；±15% 边界为 `flat` | 边界向量 | `test_b11_heat_trend_comparability_guard` | `edition.py:240-289` |
| B12 | JS `overlapR` / `segSeg` 参数对调不变 | 穷举 36×36 矩形 / 7×7 线段 | `test_b12_js_overlap_and_segment_symmetry` | `web/js/map/layout.js:25-31` |
| B13 | `clipTitle` 输出按 Unicode 码点计长 ≤ n | 穷举 5 字符串 × n∈[5,24] | `test_b13_js_clip_title_unicode_codepoint_bound` | `web/js/map/layout.js:3,9-14` |
| B14 | `splitHeadline` 三分量拼接 = `trim` 后原文 | 定点向量 | `test_b14_js_split_headline_trimmed_concatenation_identity` | `web/js/mobile-tabs.js:24-29` |
| B15 | `mergeCalendar` 往期版次与失效快轨严格隔离 | 定点向量 | `test_b15_js_merge_calendar_past_edition_isolation` | `web/js/livecal.js:55-63` |

### 1.1 B1 · Z3 SMT 内核

证明模式：先断言前提 `sat`（防止空前提造成"空真"），再把定理取反后断言 `unsat`。
六条定理均在 20 ms 内判定完毕。

#### B1a 交叉汇率与百分比复合（`layers/fx.py:48-100`）

设 `C = USD/CNY`（元/美元），`X = 外币/美元`（单位外币/美元），`p ∈ {1,100}` 为计价单位。
实现把美元报价统一折算成"每 1 美元换多少外币"，于是

```
cny_rate = C·p / X          # 元/单位外币
pair_rate = p / X           # 反向报价对（EUR/USD、GBP/USD）的美元价
```

**定理 1**：`X ≠ 0 ∧ p ≠ 0 ⟹ cny_rate / pair_rate = C`。

记 `c = ΔC/C·100`、`x = ΔX/X·100`。实现里的变化率是比值变化：

```
cny_chg = ((1 + c/100) / (1 + x/100) − 1)·100
```

**定理 2**：`1 + x/100 ≠ 0 ⟹ 1 + cny_chg/100 = (1 + c/100)/(1 + x/100)`；
等价地 `(1 + cny_chg/100)(1 + x/100) = 1 + c/100`（逆变换回到本币涨幅）。
定理 1 中的 `p` 为符号量（symbolic）；实现的 EUR/GBP 反向对恒有 `p = 1`。

#### B1b 矩形相交对称（`web/js/map/layout.js:25`）

```
overlapR(a,b) := a.x < b.x+b.w ∧ b.x < a.x+a.w ∧ a.y < b.y+b.h ∧ b.y < a.y+a.h
```

**定理**：`∀a,b ∈ ℝ⁴, a.w,a.h,b.w,b.h ≥ 0 ⟹ overlapR(a,b) = overlapR(b,a)`。
证明只需注意四项谓词各自关于 `(a,b)` 对称，合取可交换。

#### B1c Liang–Barsky 裁剪可靠性（`web/js/map/layout.js:27-36`）

线段 `P(t) = A + t(B−A)`，`t ∈ [0,1]`；开矩形 `R° = (r_x, r_x+r_w) × (r_y, r_y+r_h)`。令

```
d = B − A
p = (−d_x, d_x, −d_y, d_y)
q = (a_x−r_x, r_x+r_w−a_x, a_y−r_y, r_y+r_h−a_y)
t_i = q_i / p_i
t_enter = max(0, {t_i : p_i < 0})      t_exit = min(1, {t_i : p_i > 0})
reject  = ∃i: p_i = 0 ∧ q_i < 0
```

**定理 1（可靠性）**：`r_w,r_h > 0 ∧ ∃t₀∈[0,1]: P(t₀)∈R° ⟹ ¬reject ∧ max(t_enter,0) < min(t_exit,1)`。

**定理 2（严格分离）**：`r_w,r_h > 0 ∧ a_x < r_x ∧ b_x < r_x ⟹ reject ∨ t_enter ≥ t_exit`。
即整段落在矩形左侧时，裁剪要么被平行拒绝、要么给出空区间——不会假阳性。

#### B1d 最大余数法总和 1000（`layers/fed_rates.py:128-134` 的修复目标）

5 个桶、目标 `T = 1000` 个十分位。整数权重 `w_i ∈ ℕ`，`S = Σw_i > 0`，配额 `q_i = T·w_i/S`。

**定理 1**：`Σ q_i = T`（两边乘 `S` 后约去 `S ≠ 0`）。
**定理 2**：令 `f_i = ⌊q_i⌋`，`ρ = T − Σf_i`，`a_i ∈ {0,1}` 且 `Σa_i = ρ`，则 `Σ(f_i + a_i) = T`。
**定理 3（席位有界）**：`ρ ∈ [0, 4]`。由 `f_i ≤ q_i < f_i+1` 求和得 `Σf_i ≤ T < Σf_i+5`。

具体选择规则：按 `(−(q_i − f_i), i)` 升序取前 `ρ` 个桶各加 1（余数相同按桶序稳定）。

#### B1e 日程状态分区（`calendar_live.py:178-181`）

```
status(release_at, has_actual, now) = released    if has_actual
                                    = upcoming    if ¬has_actual ∧ release_at > now
                                    = pending     otherwise
```

**定理**：三种取值互斥且穷尽；且
`status = released ⟺ has_actual`、`status = upcoming ⟺ ¬has_actual ∧ release_at > now`、
`status = pending ⟺ ¬has_actual ∧ release_at ≤ now`。

#### B1f 紧急度分区与蕴含（`validation/normalizers.py:62-86`）

设 `u = urgent_eligible(story)`，`m = imp`：

```
severity = urgent  if u
         = major   if ¬u ∧ m ≥ 7
         = normal  otherwise
```

**定理**：`severity ∈ {urgent, major, normal}` 且三者互斥；
`severity = urgent ⟺ u`；`severity = normal ⟺ ¬u ∧ m < 7`。
最后一条保证"资格"与"标签"不会脱钩。

### 1.2 B2 · 收盘时刻的时序安全

对时区集合 `T`（`_EXCHANGE_HOURS` 的 16 个 + `Europe/Paris`）、日期网格
`D = {2026-01-15, 03-07, 03-08, 03-09, 06-15, 10-31, 11-01, 11-02, 12-15}`、
`now` 的 24 h × 2 个分钟点（:00/:30）、以及 `trade_date ∈ {∅, 当地今天, 昨天, 明天}` 穷举：

```
session(tz, now, trade_date) ∈ {intraday, close}
session = close ⟹ τ_close(tz, trade_date) ≤ τ_now          (北京时间)
session = intraday ⟹ bj_time = τ_now                        (分钟精度)
```

其中 `τ_close` 由当地收盘时刻 `(c_h, c_m)` 构造：`datetime(y,m,d,c_h,c_m, tz)` 再转北京时间。
该命题是"盘前不得把今天算成收盘"这条注释（`basis.py:39-40`）的形式化版本。
穷举样本 > 20 000 组。

### 1.3 B3 · DST 黄金向量

美东 2026 年夏令时：3 月 8 日 02:00 进入（EST→EDT，UTC−5→UTC−4），
11 月 1 日 02:00 退出（EDT→EST，UTC−4→UTC−5）。

| 日期 | 财报盘前 `bmo` 08:00 ET | 财报盘后 `amc` 16:05 ET | FOMC 14:00 ET |
|---|---|---|---|
| 2026-03-08（EDT） | `12:00Z` | `20:05Z` | `18:00:00Z` |
| 2026-11-01（EST） | `13:00Z` | `21:05Z` | `19:00:00Z` |

两套体制的 `bmo` 相差 1 小时；时段待定（`session=""`）按盘后 `amc` 估算。

### 1.4 B4 · 点阵图中位数

对多重集 `M = { r_i 重复 c_i 次 }`，排序后

```
med(M) = x_(k)                     若 |M| = 2k+1
       = (x_(k−1) + x_(k)) / 2      若 |M| = 2k
```

`_exact_median` 返回 `round(med(M), 3)`。穷举 `rates = (3.75, 4.0, 4.25, 4.5)`、
`c_i ∈ [0,3]` 的全部 255 个非空组合，奇偶人次都覆盖；空集返回 `None`。

### 1.5 B5 · 热度单调性

```
V(s,n) = min(1, 0.8·ln(1+min(s,30))/ln 12 + 0.2·ln(1+min(n,60))/ln 40)
D(a)   = 0.5^(max(0,a)/h(status)),  h ∈ {developing:36, new:24, ongoing:14, 其它:24}
H(s,n,status,a) = round(min(100, 100·V·D), 1)
```

`ln` 严格递增、`D` 关于 `a` 严格递减，故连续版本满足
`∂H/∂s ≥ 0`、`∂H/∂n ≥ 0`、`∂H/∂a ≤ 0`；输出四舍五入到 0.1 后只能保证**非严格**不等式。
穷举 `s∈[0,30]`、`n∈[0,60]`、`a∈{0,1,2,5,10,24,36,48,100}`、4 种 status。

### 1.6 B6 · 旧闻衰减幂等

`apply_staleness_decay` 在 `StoryMetaStore` 里记录已施加系数 `α`。给定本版 `generated`，
目标系数 `τ` 是常量：

```
若 τ < α:  importance ← round(importance·τ/α, 1);  α ← τ
否则:      不变
```

对同一 `generated` 再调一次，`τ = α`，条件不成立，故 `D∘D = D`。
`heat` 是 `(s,n,status,age)` 的纯函数，`imp = imp_from_importance(importance)`，
两者也随之不变。测试先确认第一次确实打了折（否则幂等是空真），再连续调用三次比对。

### 1.7 B7 · 关联图不变量

设 `I` 为事件 id 集合，`K = {cause, same_thread, market, response}`。`filter_links` 的输出满足：

```
1. a, b ∈ I ∩ ℤ
2. a ≠ b
3. {a,b} 作为无向键唯一
4. kind ∈ K
5. 0 < |reason| ≤ 30
6. |out| ≤ min(limit, |I|·(|I|−1)/2)
```

`_reindex_stories` 用双射 `π: 旧 id → 新 id` 重写端点。由于 `π` 是单射，
`a ≠ b`、无向唯一性、端点有效性全部保持，条数与 `kind`/`reason` 逐条不变。
测试用 45 条合法对验证 `limit=35` 截断，再用 4 条事件的排列验证重编号。

### 1.8 B8 · 版次排序键

Python：`κ(id) = (date, h(suffix))`，其中 `h(am)=7`、`h(pm)=17`、`h("HH")=HH`、其它 `−1`。
JS：`K(id) = epoch(date 00:00+08:00) + 3600·10³·h(suffix)`。

因为 `epoch` 关于日期严格递增、且 `h` 在两份实现里相同，`κ` 与 `K` 给出同一全序。
测试集合覆盖 `am/pm/00/06/21` 与新日期 `2026-11-25-00`，要求两侧倒序结果逐位相等。

### 1.9 B9 · 二元组 Jaccard

`_bigrams(t)` 为去空白后的相邻字符二元组集合（单字符退化为 `{t}`，空串退化为 `∅`），
`J(A,B) = |A∩B| / |A∪B|`。性质：

```
J(A,B) = J(B,A)                    （对称）
0 ≤ J(A,B) ≤ 1                     （值域）
A ≠ ∅ ⟹ J(A,A) = 1；J(A,∅) = 0
A ⊆ B ⊆ C ⟹ J(A,C) ≤ J(B,C)        （同属 C 时 J(X,C) = |X|/|C|）
```

该系数是两道去重闸的度量：主线 history 用阈值 0.6（`edition.py:189`），
上一版事件补配用 0.8（`stories/__init__.py:_fill_prev_map`）。

### 1.10 B10 · 紧急度全域性

```
urgent_eligible(s) = s.cat ∈ {conflict, disaster, economy}
                   ∧ s.imp ≥ 8
                   ∧ ( regex_cat(title+brief) ∨ (cat = economy ∧ extreme_move(text)) )
```

`regex_cat` 按类别各用各的词表；`核` 只认完整短语（`核武器|核弹|核打击|…`），
因此 `核`、`核心PCE公布`、`核实`、`审核` 都不触发。`extreme_move` 只认
"市场语境 + 单日幅度 ≥ 5%"（`_URGENT_MOVE_MIN = 5.0`），宏观同比（CPI/GDP…）被排除。

穷举 8 种 cat（含缺省）× `imp ∈ [0,11]` × 6 个标题，断言返回值属于三值集合，且
`severity = urgent ⟺ urgent_eligible`（`severity_of` 不做每版 ≤3 的封顶，
封顶在 `apply_severity`）。

### 1.11 B11 · 热度趋势可比性闸

```
comparable = (old_heat > 0) ∧ (cur_heat 存在)
             ∧ ( old_stats 含 ok_feeds ? J(old_ok, cur_ok) ≥ 0.5
                                     : |cur_feeds − old_feeds| / old_feeds ≤ 0.4 )

δ = round((cur_heat − old_heat) / old_heat · 100, 1)
trend = up    if δ > 15
      = down  if δ < −15
      = flat  otherwise
```

边界：`δ = ±15.0` 恰为 `flat`（严格不等号）；`J = 0.5` 恰为可比；
feeds 计数口径的 `0.4` 也含等号（`≤`）。旧热度为 0、缺字段、新事件分别给 `unknown`/`new`。

### 1.12 B12–B15 · 前端纯函数

- **B12** `overlapR(a,b) = overlapR(b,a)`；`segSeg(a,b,c,d) = segSeg(c,d,a,b)`（orientation 行列式反对称）。
- **B13** `clipTitle(t,n)` 三条分支：`|t| ≤ n` 原样返回；命中 `[\s，、：:；]` 时取前 `i ≤ n` 个码点；
  否则 `n−1` 个码点 + `…`。故 `|[...clipTitle(t,n)]| ≤ n`（`n ≥ 5`）。
- **B14** `splitHeadline(t)` 先 `trim`，再按首个 `[；;。]` 切三段；`i ≤ 0` 或 `i ≥ len−1` 时
  返回 `[t,"",""]`。两种情况下 `a+p+b = trim(t)`。
- **B15** `mergeCalendar(cal, live, {latest,nowMs})`：`latest = ⊥` 或 `liveFresh = ⊥` 时
  返回 `cal` 本身（引用相等）；仅当 `latest = ⊤` 且 `liveFresh = ⊤` 才叠加 `OVERLAY` 字段。
  `liveFresh` 要求 `schema = 1` 且 `now − asof ≤ 2h`、`asof − now ≤ 10min`。

---

## 2. 反例档案（A1–A14）

A1–A10、A14 在当前 HEAD 上失败，测试标记 `xfail(strict=True)`：修复合并后自动
`XPASS(strict)`，提醒移除标记。A11–A13 是 Phase 1 的"疑似反例"，经证明**不是 bug**，
以普通测试固化契约。

### A1 · 闸门兜底不收敛

- **最小复现**：`title = "重磅消息：央行宣布降息。"`、`brief = "重磅消息满天飞。"`，`client=None`。
- **当前结果**：`report["residual"] = 2`；`title = "重磅消息"`、`brief = "重磅消息：央行宣布降息。"`。
- **根因**：`_text_targets` 先处理 `brief`。删句后 `brief` 兜底为 `obj["title"]`（仍是脏标题）；
  随后 `title` 删句为空，`_fallback_title(brief)` 按 `：` 切开取第一段，正好留下禁词"重磅消息"。
  单趟流程没有回头复检，`residual` 直接计入残留。
- **修复设计**：把兜底改成收敛循环（≤3 轮）：
  ① 命中 `_WORDING_RE` 时先删除匹配短语本身；② 仍脏且字段为空时，从**已清洗**的 brief/title
  取第一个干净分句；③ 复检直到 `find_violations(field) = ∅`；`residual` 只在收敛后统计。
  不变量：`residual = 0 ∧ find_violations(title) = ∅ ∧ find_violations(brief) = ∅`。

### A2 · 否定词作用域越过主句谓语

- **最小复现**（事实 `team=off, near_inverted=false`）：
  `"不是汇金的国家队进场。"`、`"不看好股市的国家队护盘。"`、`"不是因为收益率倒挂才降息。"` → 全部 `[]`。
- **根因**：`rules.py:43` 的 `_NEG_TAIL = (?:未|没|无|不|否认|并非|尚未|别)[^。；，]{0,8}$`
  允许否定词与谓语之间夹 8 个任意字符，跨过了关系从句标记"的"；
  `_check_inversion` 另有 `(?:未|无|没有|不|不再|走出|结束|修复)[^。；，]{0,6}倒挂`，同样过宽。
  于是"不看好股市的 / 国家队护盘"被当成"未护盘"，"不是因为收益率 / 倒挂"被当成"未倒挂"。
- **修复设计**：分句内否定 + 关系从句屏障：
  ① 先在 `[，,、；;。：:]` 处切分句；② 否定词与谓语之间若出现"的"，否定属于从句/限定语，
  不作用于主句谓语；③ 倒挂规则只认紧邻否定的 `未/没有/不再/尚未 + (仅限副词) + 倒挂`，
  其余提及视为预设断言并触发规则。必须保留真否定：`没有国家队护盘`、`国家队未护盘`、`收益率未倒挂`。

### A3 · 美联储概率逐项 round 后总和漂移

- **最小复现**：`_norm_probs` 权重 `(1,1,1,1,2)` → `{16.7,16.7,16.7,16.7,33.3}`，`Σ = 100.1`；
  `(1,2,3,2,1)` 与 `(0,0,1,1,1)` → `Σ = 99.9`。
- **根因**：`round(w_i / S · 100, 1)` 对每个桶独立取整，误差不抵消；
  下游 `_consensus`/`_scenarios` 直接把这些数相加，`hawkish + consensus + dovish` 也随之漂移。
- **修复设计**：在"十分位整数"上做最大余数法（B1d）：`T = 1000`、`f_i = ⌊T·w_i/S⌋`、
  `ρ = T − Σf_i`，按 `(−余数, 桶序)` 取前 `ρ` 个各加 1，输出 `p_i = a_i/10`。
  不变量：在十分位整数域 `Σ a_i = 1000`；浮点输出按 0.1 精度求和为 `100.0`，
  三情景之和同样按 0.1 精度为 `100.0`（Z3 已在整数域证明严格相等，见 B1d）。

### A4 · 科学计数法与 M/K 单位解析错误

- **最小复现**：`surprise(1e-5, 0.002)` → `"beat"`（应 `miss`）；
  `surprise(1e20, 2e19)` → `"miss"`（应 `beat`）；`surprise("0.3M", "300K")` → `"miss"`（应 `inline`）。
- **根因**：浮点走 `repr()` 后再用 `[-+]?\d+(\.\d+)?` 搜索：`"1e-05"` 只匹配到 `1`，
  `"1e+20"` 也只匹配到 `1`，量级信息丢失；字符串里的 `M/K` 后缀根本没进语法。
- **修复设计**：① `int/float` 直接取数值，不再经 `repr` 解析；② 字符串语法扩为
  `[+-]?\d+(\.\d+)?([eE][+-]?\d+)?`；③ 统一后缀表 `K=10³, M=10⁶, B=10⁹, T=10¹², 万=10⁴, 亿=10⁸`，
  actual 与 forecast 用同一套缩放；④ 小数位取"缩放后尾数的小数位"（后缀不增加精度），再量化比较。

### A5 · 成交额增量不守恒与 0/0 判缩量

- **最小复现**：`{turnover:100, prev:50, delta:−10}` → `state = "down"`（应为 `up`，delta 应为 50）；
  `{turnover:0, prev:0, delta:0}` → `state = "down"`、文案"缩量 0 亿元"。
- **根因**：`_fact_volume_trend` 优先信任外部传入的 `delta`，不与 `turnover − prev` 核对；
  末尾 `else` 分支把 `delta = 0`（以及 `prev = 0`）统一归为 `down`。
- **修复设计**：① `turnover` 与 `prev` 都存在时一律重算 `delta = round(turnover − prev, 2)`，
  外部 `delta` 仅作缺失兜底；② `prev = 0` 时：`turnover = 0 → flat`，否则 `up`；
  ③ `prev > 0` 保留 `|delta/prev| < 0.01 → flat`。

### A6 · 3M10Y 用 1Y 冒充 3M

- **最小复现**：`{"US": {"curve": [["1Y",1,5.0], ["10Y",10,4.0]]}}` → `spread_3m10y_bp = −100`。
- **根因**：`short = min(t for t in us if t <= 1)`，随后 `short_val = y(0.25) if 有 else y(short)`，
  没有 3M 时拿 1Y 顶替，却仍以"3M10Y"名义输出。
- **修复设计**：`spread_3m10y_bp` 只在 `y(0.25)` 存在时计算：`round((y10 − y(0.25))·100)`，
  否则 `None`。`spread_2s10s_bp` 与 `near_inverted` 的短端判定保持原口径（另见澄清 4 的措辞）。

### A7 · `change_pct = −100` 时除零

- **最小复现**：`_fx_cny` / `_fx_pairs` 输入 `CNY 7.1/+1%、EUR 1.1/−100%、GBP 0.0/−100%、JPY 150/−100%`
  → `ZeroDivisionError`（`EUR` 触发 `1+x/100 = 0`，`GBP rate = 0` 同时覆盖 rate 保护）。
- **根因**：百分比复合 `(1+c/100)/(1+x/100)` 与倒数变换 `1/(1+x/100)` 在 `x = −100` 时分母为 0；
  `rate ≤ 0` 已有保护，但 `1 + x/100 = 0` 没有。
- **修复设计**：抽出全定义的安全除法 `safe_div(a,b) = a/b if b ≠ 0 else None`；
  `change_pct ≤ −100` 时该行 `change_pct = None`（或整行跳过），绝不允许 `inf/nan` 进入 JSON。
  不变量：函数不抛异常，所有输出的 `change_pct ∈ ℝ ∪ {None}`。

### A8 · 分步衰减与直达衰减不等价

- **最小复现**：`importance = 0.3`、`published = first_seen = 2026-11-28T00:00Z`、
  `generated = 25h` 后 `0.2`；再推进到 `37h` 后 `0.1`；而直达 `37h` 为 `0.2`。
- **根因**：每一步都在已取整的值上乘系数：`round(0.3·0.8,1) = 0.2`（丢掉 0.033），
  再 `round(0.2·0.6/0.8,1) = round(0.15,1) = 0.1`（二进制浮点 + 银行家舍入）。
- **修复设计**：在 `StoryMetaStore` 里保存"衰减基数" `b`（首次衰减前的 importance），
  每次输出 `importance = round(b · τ*, 1)`，`τ*` 为历史最强系数（`min`）。
  于是 `τ*(25h,37h) = 0.6`，`round(0.3·0.6,1) = 0.2`，与直达一致；幂等性仍由 `α` 保证。

### A9 · 同一事件归属多条主线

- **最小复现**：`normalize_threads([{t1:[1,2]},{t2:[2,3]}], {1,2,3}, [])` → `t1=[1,2]`、`t2=[2,3]`。
- **根因**：只对主线 `id` 去重（`while thread_id in used`），没有对 `story_ids` 做归属去重。
- **修复设计**：顺序扫描并维护 `claimed: set[int]`：
  `ids = sorted(set(raw_ids) ∩ story_ids − claimed)`，`claimed |= ids`，空主线丢弃。
  不变量：`Σ|story_ids| = |∪story_ids|`（membership 不相交），且 `∪story_ids` 不因去重而缩小。

### A10 · `segRect` 角点到角点穿透漏判

- **最小复现**：`segRect({x:-5,y:-5}, {x:10,y:10}, {x:0,y:0,w:10,h:10})` → `false`。
- **根因**：`segSeg` 用严格不等式 `o1·o2 < 0 ∧ o3·o4 < 0`；线段正好穿过矩形两个角点时
  orientation 为 0，严格不等号不成立；`ptInR` 也是严格内部，端点不在矩形内。
- **修复设计**：改用 B1c 的闭区间 Liang–Barsky：四边界求 `t_enter/t_exit` 并夹到 `[0,1]`，
  `t_enter ≤ t_exit` 且无平行拒绝即为相交。若保留 orientation 方案，必须补
  "共线 + 包围盒重叠"分支（`o = 0` 全部成立时再判投影重叠），不能简单把 `<` 改成 `≤`。

### A11 · 拥挤视口下的尽力布局（非 bug）

- **场景**：视口 `286×289`，5 个锚点挤在 `(143,144)` 附近 4 px 内，另有 1 个障碍矩形。
- **契约**：允许重叠、允许超出视口，但**不得丢卡**、不得产生 `NaN/Inf` 或非正尺寸。
- **结果**：`layoutCards` 返回 5 张卡，`x/y/w/h` 全部有限且 `w,h > 0`。
- **代码**：`web/js/map/layout.js:135`（`layoutCards`）、`themes/news.js:134-181`（候选位与兜底）。

### A12 · `splitHeadline` 首尾空白（非 bug）

- **场景**：`" 前后空白。中间 "`、`"；开头"`、`""`、无标点长句。
- **契约**：先 `trim` 再切分，`a + p + b = trim(t)`；分隔符只在 `0 < i < len−1` 时切出。
- **结果**：全部成立。调用方 `renderHeadline` 在展开态用三分量拼接，折叠态用原文，二者语义一致。

### A13 · `imp_from_importance` 只能非严格单调（非 bug）

- **公式**：`imp = clamp(⌊I/10 + 0.5⌋, 1, 10)`，`I ∈ [0,100]`。
- **鸽笼**：101 个输入 → 10 个输出，必然碰撞，严格单调不可能成立；
  正确契约是 `I₁ ≤ I₂ ⟹ imp(I₁) ≤ imp(I₂)`，且 `imp(0)=1, imp(50)=5, imp(100)=10`。
- **结果**：0–100 全量断言通过；`len(set(mapping)) ≤ 10` 且存在相邻相等。

### A14 · 脏未来收盘时间与 `first_seen` 倒挂

- **最小复现 1**：`index_rows_at` 输入 `{session:"close", bj_time:"2099-01-01 05:00", trade_date:"2026-11-27"}`、
  `at = 2026-11-27T10:00Z` → 原样返回 2099 年时间。
- **最小复现 2**：`apply_first_seen` 上一版 `first_seen = "2099-01-01T00:00:00Z"`、
  `generated = "2026-11-30T01:00:00Z"` → 新事件 `first_seen` 仍是 2099。
- **根因**：`index_rows_at` 只在 `session`/`bj_time` 缺失时补齐，对"存在但非法"的值不做校验；
  `apply_first_seen` 无条件继承 `previous.first_seen`。
- **修复设计**：① `index_rows_at` 校验 `bj_time ≤ at`（北京时间）且 `trade_date ≤ 当地今天`，
  违反则按 `at` 重新推导 session/close；② `apply_first_seen` 取
  `first_seen = min(parse(previous.first_seen or prev.generated or generated), parse(generated))`，
  未来值直接钳到 `generated`（`event_key` 不变，避免 RSS guid 抖动）。

---

## 3. 规格澄清（5 条）

### 3.1 `top` 长度与 schema

契约写"`top` 是 5 个 id"，`pick_top(n=5)` 最多返回 5 个、池子不足时更少，
而 `validation/schema.py:302-305` 硬性要求 `len(top) == 5`。版次事件不足 5 件时三者冲突。

**澄清**：一般界与常态等式分开写：

```
len(top) ≤ min(5, |E|),  E = stories \ superseded      （一般界）
len(top) = 5  当 |E| ≥ 5                              （常态，schema 的硬要求）
|set(top)| = len(top)   ∧   ∀i: top[i] ∈ ids          （去重与存在性）
```

不足 5 件时不得用重复 id 凑数；schema 应按 `min(5, |E|)` 校验
（建议改 `schema.py` 的期望长度，而不是放宽为任意长度）。

### 3.2 并列允许的排序

契约文字写"按 `scores.importance` 严格降序"，但 `schema.py:312-321` 只对
**非 pinned** 项检查"单调不增"并给 warning。两者措辞不一致。

**澄清**：可测试的谓词是非严格单调：

```
∀ i < j, top[i] ∉ pinned:  importance(top[i]) ≥ importance(top[j])
```

`pick_top` 末尾 `sorted(chosen, key=−importance)` 是稳定排序，并列时保留
"多源优先 → 单源补位"的插入顺序。只有所有 importance 互不相等时才谈"严格降序"。
pinned 项允许破坏单调性，这正是 schema 排除它们的原因。

### 3.3 pinned 与 superseded 的优先级

`pick_top` 的 pinned 循环（`stories/rank.py:353-357`）在 superseded 过滤之前执行；
多源/单源循环才检查 `not store.get(s).superseded`。因此一个人工置顶的"已被反转"事件
仍可能进入 `top`。

**澄清**：pinned 是**合规候选之间**的优先级，不是语义排除的豁免。被反转（superseded）
的事件不得进入 `top` / `hot` / `headline`：

```
superseded(s) ⟹ id(s) ∉ top
```

修复方向：pinned 循环同样加 `not store.get(s).superseded` 条件（国内保底换人逻辑已经这么做了）。
这是代码级缺口，需要 `StoryMetaStore` + 聚类元数据才能复现，本套件未写成可执行反例。

### 3.4 美联储 ±50bp 边界的措辞

`OUTCOME_SPECS` 的五个桶是
`{−50: 降息 ≥50bp, −25: 降息 25bp, 0: 维持不变, +25: 加息 25bp, +50: 加息 ≥50bp}`
（`layers/fed_rates.py:17`）。首尾两桶是**半开射线**，不是闭区间。

**澄清**：`_fact_target_phrase`（`layers/facts.py:221-236`）的措辞必须按桶的拓扑选择：

```
bp = +50 → "升至 {low:.2f}% 以上"      （锚在近端下沿，含等号）
bp = −50 → "降至 {high:.2f}% 以下"     （锚在近端上沿，含等号）
bp =   0 → "维持 {low:.2f}%–{high:.2f}%"
bp = ±25 → "升至/降至 {low:.2f}%–{high:.2f}%"
```

恰好 ±50bp 的变动属于 `≥50bp` 桶（下界含等号）；`以上/以下` 在中文里是非严格的，
与 `≥ / ≤` 一致。禁止把 ±50bp 桶写成闭区间 `a%–b%`，那会把无界射线说成有界区间。

### 3.5 Jaccard 与重叠系数的热度闸

`apply_heat_trend` 用 `|A∩B| / max(|A∪B|,1)`，即 **Jaccard**，阈值 0.5；
`edition.bigram_jaccard` 同一定义，阈值 0.6/0.8。历史上曾有"重叠系数"
`|A∩B| / min(|A|,|B|)` 的说法，二者在集合包含时结论完全不同。

**澄清**：统一采用 Jaccard：

- 对称，且对"信源集合扩张"敏感——一轮新增大量信源时 Jaccard 下降，正确判为不可比；
- 重叠系数在一个集合包含另一个时恒为 1，会在信源扩张后误判可比；
- 空并集返回 0（不可比），不得返回 1。

阈值语义：热度闸 `J ≥ 0.5`；主线 history 去重 `J ≥ 0.6`；上一版事件补配 `J ≥ 0.8`。

---

## 4. 运行与验收

```bash
cd pipeline
PYTHONPATH=. .venv/bin/pytest tests/test_invariants_formal.py -v
# 34 items: 23 passed, 11 xfailed, 0 failed, ~1s
```

- `-rx` 查看 11 条 XFAIL 的 `reason`（每条对应一个 `COUNTEREXAMPLE A#`）。
- `--runxfail` 可把反例当普通测试跑，直接看到 `residual=2`、`100.1`、`ZeroDivisionError`、
  `0.1 != 0.2` 等真实复现现场。
- 修复 A1–A10/A14 后，对应测试会变成 `XPASS(strict)`（计为失败），此时删除该测试的
  `xfail` 标记即可。
- 若本机没有 `node`，B8、B12–B15 与 A10–A12 会 `skip`（`shutil.which("node")` 守卫）。
