# 生产变更智能协同系统 (PCIC) — 前端实现规格书 (供 Antigravity Opus 5.5 High 执行)

## 一、 目标与交付要求
1. 在 `e:\work\pcic` 下构建一套**工业级、高信息密度、可直接路演演示的生产变更智能协同系统前端界面**（建议存放在 `frontend/` 目录，并在 `backend/main.py` 中通过 FastAPI `StaticFiles` / 路由挂载，使得启动 `python -m uvicorn backend.main:app` 后直接访问 `http://localhost:8000` 即可使用整套系统，或者前后端一体零配置开箱即用，同时保证现有的 `pytest` 17 项测试 100% 继续通过！）。
2. 请先仔细阅读 `BACKEND_SPEC.md`、`backend/main.py`、`backend/models.py`、`backend/seed.py`、`backend/workflow_engine.py`、`backend/ai_assessor.py`、`backend/traceability_config.py` 和 `backend/supply_chain_sandbox.py`，完全对接现有后端的全部 RESTful API。
3. **关键交互约定**：后端所有写接口都从请求头读取 `X-Actor` 和 `X-Department`（需支持 URL 编码中文，如 `encodeURIComponent("洪佳萍")`、`encodeURIComponent("业务部")`）。因此前端顶部导航栏必须包含一个醒目的 **「当前角色/部门切换器 (Role Switcher)」**（可一键切换：`业务部-洪佳萍`、`工程部-陈学文`、`计划部-何巧玲`、`采购部-任巧利`、`生产部-胡高见`、`品质部-王工`、`财务部-孙光阳`、`副总经理-方总`、`开发部-金海娣`、`系统管理员-Admin`），以及一个 **「对外数据脱敏开关 (`desensitize=true/false`)」**！

## 二、 必须覆盖的 5 大核心视图板块（对应赛题评分标准 110 分）

### 1. 工作台与全流程协同视图（第一层 · 流程与数据基线）
- **待办与进度看板**：展示所有 ECN 变更单列表（含两张真实 PDF 种子单：`REAL-ECN-20261027-01` 三拓增加合格证变更、`REAL-ECN-20261007-02` 山泽纸箱变更，以及历史返单变更链）、当前所处 7 阶段状态机进度条（`草稿/待校验` → `库存盘点与部门评估` → `待副总最终核准` → `一票否决退回` → `ECN发布与签收执行` → `品质追踪` → `结案归档`）。
- **仿真 `YL-RD4-001` 结构化数字变更单详情 & 编辑器**：
  - 表头信息（表单编号、版本、工厂、客户、产品品号、客户料号、生产中变更 vs 返单变更关联父版本、切换条件按订单/批次/时间）。
  - 变更前后对比与图纸附件信息。
  - **四方库存查询面板**（成品-业务部、半成品-计划部、材料-仓库、材料-采购部，支持在线编辑保存 `PUT /api/ecns/{ecn_id}/inventory`）。
  - **七方可行性审核与一票否决会签矩阵**（工程、业务、计划、生产、采购、品质、财务）：直观展示各部门是否必审、当前状态（待审/已同意/已否决/已过期 EXPIRED）、原价 vs 现价；支持当前角色在线提交“同意”或“一票否决（不同意）”(`POST /api/ecns/{ecn_id}/reviews/{department}`)。
  - **副总最终核准 (`POST /api/ecns/{ecn_id}/final-approval`)**、**正式发布 ECN (`POST /api/ecns/{ecn_id}/release`)**、**生效记录 (`POST /api/ecns/{ecn_id}/effective`)**。
  - **7 部门 ECN 通知签收、存量处置执行 (`PUT /api/ecns/{ecn_id}/dispositions/{item_id}`) 与异常问题反馈/闭环 (`POST /api/ecns/{ecn_id}/issues`)**。
- **新建 ECR / 返单变更弹窗 (`POST /api/ecns`)** 与 **全程留痕审计时间轴 (`/api/ecns/{ecn_id}/audit`)**。

### 2. AI 辅助评估与可解释人工复核面板（第二层 · 核心必做 + 15% 硬性可解释分）
- 在单据详情页提供醒目的 **「AI 智能评估与风险 Copilot」** 专区，支持一键触发并展示三类 AI 评估（`POST /api/ecns/{ecn_id}/assessments/{kind}`，`kind` 为 `validation` / `routing` / `copilot`）：
  1. **缺漏校验与存量自动归集 (`validation`)**：高亮展示表头漏填项与 AI 从图纸/正文推理出的候选值（如 `KT0469`、`深圳山泽基业`、`三松包装`）、自动归集的 WMS/MES 存量候选、以及合规预警（如 `黄260/黑40` 未选消化方式、`95但未清点20` 账实不清、`1200只` 在制纸箱漏选处置、财务部漏签字）。
  2. **变更类型识别与制度驱动动态路由 (`routing`)**：展示简单/复杂变更判定、推荐必审部门及制度依据引用（如引用 `YL-SL3-001 B/0` 解释为何新增物料或纸箱涨价必须强制财务部评审）。
  3. **四维风险量化与存量处置建议 (`copilot`)**：可视化展示 **交期风险、成本风险（如涨幅 +13.59%、潜在呆滞 5916 元）、质量与检测设备匹配（如破裂强度试验机）、物料齐套风险**，以及 AI 推荐的存量处置方式与责任人。
- **硬性要求 — 可解释与人工干预控件**：每一项 AI 建议卡片都必须清晰显示 `置信度 (Confidence)`、`推理依据 (Explanation)`、`引用条款 (Rule References)`，并提供 **「一键采纳 (ACCEPT)」、「修改后采纳 (MODIFY)」、「驳回并手写意见 (OVERRIDE)」** 三个交互按钮（调用 `POST /api/ecns/{ecn_id}/assessments/{kind}/review`），直观体现“AI 只作参考，业务人员掌握最终决定权”！

### 3. 三条开放设计规则交互专区（必做）
- **规则 1（退回后修改重审 Diff 预览与重提）**：当单据被一票否决处于 `REJECTED_RETURNED` 时，支持修改字段并调用 `POST /api/ecns/{ecn_id}/resubmission-diff` 预览属于「局部重审（仅重置业务/财务）」还是「全量重审（全部门 EXPIRED）」，并一键重提 (`POST /api/ecns/{ecn_id}/resubmit`)。
- **规则 2（SLA 超时升级与不在岗授权代办）**：展示 SLA 催办与升级事件 (`/api/ecns/{ecn_id}/sla`)，支持模拟触发 SLA 检查 (`POST /api/ecns/{ecn_id}/sla/check`) 和新增不在岗代办授权 (`POST /api/ecns/{ecn_id}/delegations/{department}`)。
- **规则 3（三个 100% 结案门禁看板）**：调用 `GET /api/ecns/{ecn_id}/closure` 实时展示「部门 100% 签收」、「非零存量 100% 处置完成」、「异常问题 100% 闭环」三项门禁红绿灯及阻塞原因，满足后支持品质部一键结案归档 (`POST /api/ecns/{ecn_id}/close`)。

### 4. 供应链与 MES 排产联动沙盘（延伸方向 · 10 分创新加分闭环）
- **上下游 BOM 传导拓扑 (`GET /api/supply-chain/bom/{item_id}`)**: 输入或点击变更料号（如 `KT0469`、`3304843`、`BOX-SZ-380`），展示向上追溯（供应商如三松包装、采购 PO、在途交期）与向下传导（半成品、成品、客户交付订单批次）。
- **物料齐套率校验 (`GET /api/ecns/{ecn_id}/kitting`)**：展示受影响工单的齐套率进度条、缺料清单及替代/挪用/催交建议。
- **MES 产线排产重算与一键回退 (`POST /api/ecns/{ecn_id}/schedule`)**：展示甬联电子真实产线（进口罗森泰串联机、高登成缆绞线机、成品包装贴标线等）当前工单排程（`GET /api/factories/{factory_id}/work-orders`），点击「模拟变更重排」后对比展示：**延期订单数变化、产线负荷变化、换线/返工切换成本 (RMB)、各工单重排前后时间对比表**，并提供计划部/副总专属的 **「确认应用排程 (CONFIRM)」与「一键回退排程 (ROLLBACK)」** 按钮！

### 5. 版本追溯、统计报表、规则配置与自然语言助手（第三层 · 必做）
- **历次变更与版本演进树 (`GET /api/traceability`)**：按客户、产品品号（如 `KT0469` 的 `V1.0 -> V1.1 -> V2.0`）查看版本演化与字段 Diff。
- **统计分析看板 (`GET /api/reports`)**：客户变更频次、变更原因分布、累计成本影响等可视化图表。
- **多工厂动态路由规则配置 (`GET / PUT /api/factories/{factory_id}/routing`)** 与 **WMS 库存实时同步 (`POST /api/factories/{factory_id}/inventory/sync`)**。
- **自然语言交互查询助手 (`POST /api/nlq`)**：支持输入或点击预设高频问题（如 `"查一下KT0469近半年改过几次、改了什么"`、`"山泽纸箱变更那单采购单价涨了多少、有哪些风险"`、`"统计各客户的变更频次"`），即时渲染结构化数据与自然语言回答。
