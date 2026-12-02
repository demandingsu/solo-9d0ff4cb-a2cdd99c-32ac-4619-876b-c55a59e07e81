# 交付说明 · 耳机分配表（两段录音 · 最少换耳机）

## 1. 需求对照

| 需求 | 落地 |
| --- | --- |
| 演练页加一张耳机分配表 | `templates/index.html` 新增第 4 节「耳机分配表 · 两段录音」，`static/app.js` 新增完整编辑/计算/渲染逻辑，`static/styles.css` 新增样式 |
| 从当前接法的最多 8 副耳机里分配 | 可用池 = 当前接法已登记的耳机（即送声线路的目标耳机），硬上限 `assignment.MAX_POOL_HEADPHONES = 8`；超过 8 副返回 400 并提示精简 |
| 最多 6 人，各填在哪段进棚 | 人员编辑器最多 6 行；每人勾选「首段进棚 / 第二段进棚」（至少一段），上限 `MAX_PEOPLE = 6`，超过返回 400 |
| 每段要听/不能听哪些话筒 | 每人每段独立的必听/禁听逗号名单（支持 `, ， 、` 分隔），必听/禁听冲突在提交时 400 |
| 按当前开着的送声线核对 | 服务端用 `state.open_network()`（排除 `closed` 线）汇总每副耳机实际收到的话筒；匹配规则 = 必听全到达且禁听零到达。前端有同规则的实时「当前开线符合：…」提示 |
| 每段给每个进棚的人分一副符合名单的耳机 | 求解器为每段构造人→耳机的合法边，输出逐人分配与逐副核对（heard/missing/leaking/ok） |
| 同一段内一副只给一人 | 两段各自的耳机位掩码做独占约束；测试断言每段耳机编号无重复 |
| 两段都进棚的人里换耳机人数最少 | 目标函数 = 双段人员 `h1 != h2` 的计数；带位掩码记忆化 DFS 求**精确最优**，并与独立全枚举暴力在 120 组随机实例 + 示例上对照 |
| 登记首段已发耳机，重排锁定且须符合首段名单 | `issued: {人员id: 耳机id}`；锁定是首段硬约束，且锁定耳机必须通过首段名单核对；违规/重复登记/登记给未进首段者均判无解并给证据 |
| 接法、人员要求或领用记录有变，旧表即作废 | 前端对分配输入算稳定签名；签名变化即显示红色作废条并把旧表置灰禁点，重算后清除；登记/撤销领用自动重算 |
| 排不出就说明，保留已发记录 | 无解返回 HTTP 200 + `assignment.feasible=false`、`reason`/`failures`（逐副缺必听/串入禁听、人数容量、Hall 冲突子集、领用违规）；响应回显 `issued`，前端领用 chips 不清空 |
| Docker Compose 启动，从演练页演示 | `docker-compose.yml` 不变（8000 端口、非 root、只读根 FS）；`Dockerfile` 的 COPY 已加入 `assignment.py`；页面打开后自动载入示例接法并自动算出示范分配表 |
| 交付前核对、试跑跨段分配与登记后重排、写清实现/实测/余项 | 见第 4、5 节；新增 30 个测试，全量 53 个通过；Playwright 驱动真实页面 16/16 检查通过 |

## 2. 改动文件

| 文件 | 改动 |
| --- | --- |
| `assignment.py` | **新增**（约 560 行）：分配领域模型、载荷校验、开线收声汇总、精确最优求解（记忆化 DFS + 字典序稳定 tie-break）、无解取证与序列化 |
| `app.py` | 导入 `assignment`；`GET /api/meta` 增 `max_people=6`、`max_assign_headphones=8`；新增 `POST /api/assign`；`GET /` 传入两个上限模板变量 |
| `templates/index.html` | 新增第 4 节面板：可用耳机池、计算/示例/添加人员工具条、人员编辑列表、领用登记区（chips + 下拉登记）、作废条、结果容器 |
| `static/app.js` | 新增约 530 行分配模块：5 人内置示例名册、签名失效、客户端同规则核对提示、人员/领用编辑、`/api/assign` 调用与结果渲染（人员表 + 两段看板 + 逐副核对 + 行内登记/撤销）；接入既有 `adopt()`、线路/耳机行编辑与启动流程，首屏自动计算 |
| `static/styles.css` | 新增分配表面板样式（池 chips、人员/段字段、兼容提示、领用 chips/表单、作废条、看板、审计行、换耳机标记）与窄屏响应式 |
| `Dockerfile` | `COPY engine.py app.py ./` → `COPY engine.py assignment.py app.py ./`（否则镜像内缺新模块） |
| `tests/test_assignment.py` | **新增** 21 个测试：示例最优性对暴力、确定性/tie-break、领用锁定重排、一致锁定、违规领用保留、重复/越段登记、无候选证据、容量/Hall 取证、关线排除、6 人/8 副上限与各类校验、120 组随机实例对全枚举 |
| `tests/test_api.py` | 新增 9 个 `/api/assign` 接口测试（meta、页面含面板、跨段示范、领用重排、无解保留记录、400 校验等）；原 11 个测试不变 |
| `README.md` | 补充功能说明、`people/issued` 数据模型、求解方法、接口表与测试说明，指向本文件 |
| `DELIVERY.md` | 本文件 |

`docker-compose.yml`、`requirements*.txt`、`engine.py`、既有隔离求解逻辑均未改动。

## 3. 实现要点

### 3.1 分配事实来自“当前开着的线”

`assignment.heard_by_headphone(state)` 只遍历 `state.open_network().lines`
（即 `closed != true` 的线路；试关/恢复会改变该集合），把每条开线的
`source` 按出现顺序汇总到其每个目标耳机。某人某段的要求
`(must, forbid)` 与耳机的 `heard` 做集合判定：

```
match = all(must ⊆ heard) and forbid ∩ heard = ∅
```

这与隔离演练的 `engine.verify` 审计口径一致，但分配**不自动切断线路**——
它回答“在现在这堆开着的送声线下，谁能戴哪副”。若想先隔离串音，可在
第 1/3 节试关线（受理后状态被服务端采纳），接法变化会使旧分配表作废，
再点「计算分配表」即按新开线重算。

### 3.2 精确最小换法

- 池 ≤ 8、人 ≤ 6，每人最多两个段选项；搜索空间用两个 8-bit 掩码
  （`mask1/mask2` 记录两段已占用耳机）做记忆化 DFS，状态
  `(人员序号, mask1, mask2)`，每状态返回 `(最小换人数, 字典序最小的
  逐人 (h1,h2) 选择)`。
- 双段人员的边代价为 `[h1 != h2]`，单段人员代价 0；段间耳机可复用
  （两段先后进行），所以可行性按段独立，目标通过联合 DFS 精确优化。
- 领用记录把对应人员首段候选收缩为已领耳机，且仅当该耳机在合法边集合中
  （即符合首段名单）；否则该人无选项 → 无解并给出领用证据。
- 同优解按人员顺序、耳机 id 元组字典序取最小，保证页面与测试稳定。

### 3.3 无解取证

按顺序收集：领用类硬冲突（重复登记同一副、登记给未进首段者、锁定耳机
不符合名单并附逐话筒原因）→ 每人每段零候选时逐副列出
「耳机 X 缺必听 A / 串入禁听 B」→ DP 失败后按段做容量判断与子集枚举
找最小 Hall 冲突（点名人员与他们共同符合的耳机）。所有信息进
`failures`，`reason` 汇总成一句中文；响应仍 200，`issued` 与 `people`
原样回显。

### 3.4 前端作废与保留

- `assignSnapshot()` 覆盖线路五元组、耳机池 id、人员（姓名/勾选/四段
  名单）、领用条目；`stableJSON` 排序键后签名。
- 每次成功计算记录 `lastAssignSig`；任何编辑/服务端状态采纳后
  `refreshStaleBar()` 比较签名：不一致则显示红色作废条、结果区置灰
  （`pointer-events:none`），但旧表仍可见。
- 领用登记/撤销、示例填入会立即重算；计算期间用 `assignBusy +
  assignQueued + assignSeq` 做串行化与过期响应丢弃。
- 领用记录是独立于 `assignData` 的页面模型，任何 200 无解或 400 都
  不会清空它；chips 区始终渲染当前记录并可逐条撤销。

## 4. 演示脚本（Docker Compose）

在装有 Docker 的机器上（本交付沙箱无 Docker 引擎，见第 6 节）：

```bash
cd /workspace
docker compose up --build
# 浏览器打开 http://localhost:8000
```

页面加载后会自动：载入内置示例接法（12 条线 / 4 副耳机
Singer、Drummer、Guitarist、Bassist，12 条线全开）→ 自动算出
5 人示范分配表。推荐演示路径：

1. **跨段分配**：第 4 节可见首屏表。示例名册的最优解为**最少换 1 人**：
   - 林岚（双段）：首段 `Guitarist` → 二段 `Guitarist`（同副）
   - 阿鼓（双段）：首段 `Singer` → 二段 `Bassist`（**换**；其首段名单
     只符合 Singer/Guitarist，二段只符合 Drummer/Bassist，必然换）
   - 小弦（双段）：`Drummer` → `Drummer`（同副）
   - 阿键（仅二段，必听 Kick）：二段 `Singer`
   - 阿和（仅首段，必听 Click）：首段 `Bassist`
   - 两段各 4 人次，每段 4 副耳机一一对应。
2. **登记领用后重排**：在阿鼓首段行点「登记此副」（登记建议的 Singer，
   结果不变，出现「已登记发出」标记）；再用下方登记表单把
   「阿鼓 → Guitarist」登记为实际已发（一副同样符合其首段名单但与建议
   不同的耳机）→ 自动重排，最少换法变为 **3 人**：
   林岚 `Drummer→Guitarist`、阿鼓 `Guitarist→Bassist`（锁定）、
   小弦 `Singer→Drummer`。
3. **排不出且保留记录**：登记表单选「林岚 → Singer」（Singer 经未关的
   L2 仍收到她禁听的 Kick）→ 红色无解面板给出
   「已发记录不符合首段名单：…耳机「Singer」串入禁听 Kick」，
   上方两条领用 chips（阿鼓→Guitarist、林岚→Singer）仍在。
4. **旧表作废**：改动任意人员姓名/名单，或在第 1 节点「试关」一条线
   （如 L3），第 4 节立即出现「旧表已作废」红条并置灰；点
   「计算分配表」按最新输入重算。
5. 也可点「填入分配示例」重置名册并重算；「+ 添加人员」最多到 6 人。

命令行等价试跑（容器或本地起服务后）：

```bash
curl -s localhost:8000/api/meta
curl -s -X POST localhost:8000/api/assign -H 'Content-Type: application/json' \
  --data @payload_demo.json            # 见 tests/test_api.py::ASSIGN_PEOPLE
```

## 5. 实测结果（本沙箱真实执行）

环境：Debian 12 容器，Python 3.11.2（用户态安装 Flask 3.1.0 /
pytest 8.3.4 / gunicorn 23.0.0），Node v22.23.4；无 Docker CLI/daemon
且无 root，故 Docker 未能在沙箱内运行（见第 6 节）。

1. **单元/接口测试**：`pytest -q` → **53 passed**
   （`tests/test_engine.py` 12、`tests/test_api.py` 20、
   `tests/test_assignment.py` 21；其中新增 30 个）。分配求解器在
   120 组随机小规模实例上与独立全枚举的可行性/最优换人数完全一致。
2. **静态检查**：`node --check static/app.js` 通过；
   `python -m py_compile` 全部模块通过。
3. **HTTP 端到端（gunicorn，与镜像同一入口）**：
   - `GET /healthz` → `{"ok":true}`；`GET /api/meta` →
     `{"max_assign_headphones":8,"max_lines":12,"max_people":6}`；
     `/` 与 `/static/app.js` 均 200。
   - `POST /api/assign` 示范名册 → `feasible=true, swap_count=1`，
     逐行分配与第 4 节预期一致。
   - 领用 `{"P2":"Guitarist"}` → `feasible=true, swap_count=3`，
     P2 首段锁定 Guitarist，其余行按证据重排。
   - 违规领用 `{"P1":"Singer"}` → HTTP 200、`feasible=false`，
     reason 含「串入禁听 Kick」，响应 `issued` 原样保留。
   - 另用 Dockerfile 同款 `gunicorn --workers 2` 在 8012 端口冒烟，
     分配接口与页面标题正常。
4. **真实浏览器驱动（Playwright + Chromium，脚本在 `/tmp/pwtest/
   verify_page.mjs`，非项目文件）**：对运行中的页面执行完整演示流程，
   **16/16 检查通过，无 console/page 错误**，覆盖：首屏自动表
   （1 换、4 池 chips、5 行、阿鼓换耳机标记、无作废条）→ 行内登记
   P2→Singer 出现 chip/徽章 → 表单登记 P2→Guitarist 后重排为 3 换且
   锁定格正确 → 改人员姓名出现作废条与置灰 → 重新计算清除作废 →
   违规领用 P1→Singer 出现红色证据面板且两条领用记录保留 →
   试关 L3 后旧表作废 → 重算成功渲染。截图存于
   `/tmp/pw_1_initial.png`、`pw_2_row_register.png`、
   `pw_3_rearrange.png`、`pw_4_stale.png`、`pw_5_infeasible_kept.png`、
   `pw_6_wiring_stale.png`（沙箱 Chromium 缺中文字体，截图里中文为
   方框，属测试环境字体问题；DOM 文本断言全部通过，用户浏览器有
   Noto/雅黑/苹方字体栈）。
5. **改动核对**：工作区既有文件与基线提交内容一致（`engine.py` 等未改
   文件与 HEAD 完全相同）；对 `Dockerfile` 的差异仅 COPY 行加入
   `assignment.py`；全部新增/修改文件均通过编译与测试。

## 6. 余项与已知限制

- **Docker Compose 未在本交付沙箱实跑**：环境内没有 `docker`/
  `dockerd`/socket，当前用户 uid 1001 无 root、无法安装。已用镜像
  声明的同一 Python 依赖与同一 gunicorn 入口（含 2 worker）在本机
  实测通过，Dockerfile 新模块 COPY 已补齐；请在有 Docker 的环境执行
  第 4 节命令做最终验收（构建会在容器内 `pip install` 锁定版本依赖）。
- **状态仍为页面内存/请求载荷，无服务端持久化**：与原演练页一致；
  刷新页面回到内置示例。领用记录在单次页面会话内、且在无解/400 时
  保留；跨刷新不保留（需求只要求重排与排不出时保留）。
- **分配池 = 当前接法登记的耳机**，不另设独立的 8 副实物台账；因此
  第 2 节若登记超过 8 副耳机，分配接口会明确 400（隔离功能本身仍支持
  任意数量耳机与 12 条线路上限）。
- **分配核对的是“当前开着的线”，不会替用户关线**；需要干净馈送时
  先走第 3 节隔离/试关流程，再接分配（接法变化会自动作废旧表提示）。
- 浏览器自动化为验证目的在 `/tmp` 安装了 Playwright 与抽取的
  Chromium 依赖库，未写入项目或依赖清单；项目运行只依赖
  `requirements.txt` 的 Flask/gunicorn。
- 未做 git 提交（用户未要求）；当前仓库索引保留了平台归档时的
  “已暂存删除 + 工作区未跟踪同名文件”状态，所有交付内容均在
  `/workspace` 工作树中，测试与容器构建均以工作树为准。
