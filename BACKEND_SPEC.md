# 生产变更智能协同系统 (PCIC) — 后端架构与业务实现规格书 (供 Codex 执行)

> **注意**：当前阶段**只做后端（Python + FastAPI + SQLite/SQLAlchemy 或 Pydantic 持久化引擎 + pytest 自动化测试）**，**先不做前端，也不调用外部 OCR/识图大模型**。
> 所有从 4 份真实 PDF（《YL-SL3-001 工程变更管理办法》、《增加合格证变更.pdf》、《纸箱变更.pdf》、《甬联电子介绍.pdf》）提取的结构化业务规则、真实变更单字段、人员姓名、产线设备数据，均已存放在 `data/pdf_extracted_knowledge.json` 中，请直接读取并作为种子数据加载！

---

## 一、 核心架构与目录要求

请在当前目录 `e:\work\pcic` 下构建清晰的 Python 后端工程：
```
e:\work\pcic\
├── data/
│   └── pdf_extracted_knowledge.json   # 已生成：真实PDF提取的制度、两份真实ECN单据、企业产线与客户数据
├── backend/
│   ├── __init__.py
│   ├── main.py                        # FastAPI 入口，暴露所有 RESTful API 接口
│   ├── models.py                      # 数据基线：完整的结构化数据模型 (Pydantic / SQLite ORM)
│   ├── database.py                    # SQLite 数据库连接与 JSON 持久化层
│   ├── seed.py                        # 种子数据生成器：加载 pdf_extracted_knowledge.json 中的2张真单 + 扩展生成历史版本链/BOM/WMS库存/采购在途/MES排产工单
│   ├── workflow_engine.py             # 第一层：流程基线状态机、一票否决、3条开放设计规则（修改重审Diff、超时升级与代办、3个100%关闭条件）、审计留痕
│   ├── ai_assessor.py                 # 第二层：可解释AI辅助评估引擎（自动归集库存、变更分类、路由推荐、B/0财务必审判断、缺漏校验、风险与处置建议、支持人工覆盖复核）
│   ├── traceability_config.py         # 第三层：历史版本树追溯、报表统计、工厂/规则动态配置、WMS外部数据源同步、敏感数据脱敏、自然语言查询(NLQ)解析器
│   └──supply_chain_sandbox.py         # 延伸创新加分(10分)：上下游BOM影响分析、物料齐套率校验与替代建议、MES排产联动与重排前后对比(含回退)
└── tests/
    └── test_pcic_backend.py           # 完整覆盖第一层、第二层、第三层、3条开放规则、3项延伸方向的 pytest 自动化测试
```

---

## 二、 必须 100% 落地的业务规则与功能清单

### 1. 第一层 · 流程与数据基线 (`models.py` & `workflow_engine.py`)
1. **结构化数据模型**（严格对齐 `YL-RD4-001` 表单）：
   - **表头与版本**：`ecn_id`、`form_code` (`YL-RD4-001`)、`version` (`A/B/C`)、`factory_id` (`CIXI-HQ` / `IDN-JKT`)、`customer_id`、`customer_name`、`product_code`（如 `KT0469`、`YL-CAT6-SZ380`）、`customer_part_no`、`apply_date`、`change_scenario`（`IN_PRODUCTION` 生产中变更 / `REPEAT_ORDER` 返单变更）、`parent_ecn_id` & `base_product_version`（返单变更强制关联原产品与历史版本，如 `V1.0 -> V1.1`）、`switch_condition_type`（`BY_ORDER` 按订单 / `BY_BATCH` 按批次 / `BY_DATE` 按时间）与 `switch_condition_value`。
   - **变更说明与附件**：`change_trigger`（客户要求 / 试产异常 / 量产品质异常 / 安规法规）、`change_types`（`规格` / `工艺` / `物料` / `标贴` / `包装` 多选）、`before_change`、`after_change`、`attachments`（附件图纸及技术参数列表）。
   - **四方库存查询 (`inventory_query`)**：
     - 成品(业务部，担当人如洪佳萍)：`in_transit_qty`、`wip_qty_total`、`wip_qty_detail`（如 `"黄260，黑40"`）、`stock_qty`、`stock_note`（如 `"库存95，但未清点20"`）。
     - 半成品&车间原料(计划部，担当人如何巧玲)：`wip_qty`、`stock_qty`。
     - 材料(仓库/物料部)：`material_name`、`stock_qty`。
     - 材料(采购部，担当人如任巧利)：`material_name`、`in_transit_qty`、`ordered_wip_qty`（如 `1200` 只）。
   - **七方可行性审核与存量处置 (`feasibility_reviews`)**：
     - 部门列表：`工程部`(陈学文)、`业务部`(洪佳萍)、`计划部`(何巧玲)、`生产部`(胡高见)、`采购部`(任巧利)、`品质部`(王工)、`财务部`(孙光阳)。
     - 每个部门记录：`required` (是否必审)、`approved` (`True`/`False`/`None`)、`opinion`、`reviewer`、`reviewed_at`、`details`（如生产部的工模状态、采购部的 `original_price` vs `current_price`、业务部的库存消化方式 `改作它用/闲置/报废/返工` + `disposition_pic` 责任人 + 导入方式 + 价格维持/重报 + 费用承担方）。
   - **最终核准 (`final_approval`)**：副总经理批示（`同意变更` / `不同意判退` / `与客户沟通后再通知变更`），分别记录**审批通过时间**与**变更实际生效时间/切换条件**。
   - **正式通知与签收执行 (`ecn_release`)**：
     - 正式修改文件勾选：`包装规范`、`品号信息`、`BOM`。
     - 开发部发行签核：核准(陈学文)、经办(金海娣/苏玲玲)。
     - 部门通知签收矩阵（`业务`、`采购`、`计划`、`生产`、`仓库`、`品管`、`财务`）：记录 `signed`、`signer`、`signed_at`、`execution_feedback`、`issue_reported`、`issue_resolved`。
2. **状态机全流程**：
   - `DRAFT` (草稿/导入待校验) → `INVENTORY_AND_EVALUATION` (库存盘点与部门可行性评估) → `PENDING_FINAL_APPROVAL` (待副总最终核准) → `REJECTED_RETURNED` (一票否决/退回发起人) → `ECN_RELEASED_SIGNING` (已发布ECN待各部门签收与执行反馈) → `QUALITY_TRACKING` (品质部追踪验证) → `CLOSED_ARCHIVED` (结案归档)。
3. **一票否决硬性规则**：
   - 在 `INVENTORY_AND_EVALUATION` 或 `PENDING_FINAL_APPROVAL` 阶段，**只要任一必审部门提交 `approved = False`（不同意）**，状态机**立刻中断后续审批、核准与 ECN 发布**，整单状态直接流转为 `REJECTED_RETURNED`（退回销售/发起人），并写入不可篡改的 `audit_logs`。
4. **全程留痕 (`audit_logs`)**：
   - 任何创建、字段修改、AI建议生成、人工覆写AI建议、部门审批、一票否决、重提、签收、反馈、结案操作，均记录：`log_id`, `ecn_id`, `timestamp`, `actor`, `department`, `action`, `before_snapshot`, `after_snapshot`, `explanation`。

---

### 2. 三条开放设计规则 (`workflow_engine.py`) —— 必做且需暴露查询与执行 API
1. **规则 1：修改后重新审批 (`resubmit_after_rejection`)**
   - **设计方案**：退回后允许基于原单修订并重提（版本号自动升级，如 `A -> B`）。系统自动对修改前后的表单做 **Field-level Diff**：
     - **局部重审 (Targeted Re-approval)**：若仅修改了商务报价或费用承担（如 `price_handling`, `cost_bearer`），则保留工程、生产、品质、计划已通过的审批意见，仅重置 `业务部` 与 `财务部` 重新审批；
     - **全量重审 (Full Re-approval)**：若修改了核心技术字段（`product_code`, `before_change`, `after_change`, `change_types`, `attachments`），则所有部门原已通过的意见全部标记为 `EXPIRED`（历史留痕保留），全部门重新会签。
2. **规则 2：超时升级与不在岗代办 (`check_sla_and_escalate` & `delegate_task`)**
   - **设计方案**：按紧急度设定 SLA（紧急变更 4 小时，常规变更 24 小时）。
     - 距截止 25% 时间触发 `REMINDER` 催办提醒；
     - 超过截止时间触发 `ESCALATED` 升级（一级升级至部门主管 + PMC计划经理，超 2 倍时间二级升级至副总经理）；
     - 支持**不在岗代办/转交 (`delegate_task`)**：记录原责任人、代理人、授权原因与有效期，严禁静默自动跳过审批节点。
3. **规则 3：关闭条件 (`close_ecn`)**
   - **设计方案**：遵循《YL-SL3-001》第 5.6 条（“品质部根据 ECN 内容进行追踪变更的执行状况，并结案”），必须满足 **“三个 100%”** 门禁校验才允许关闭：
     - ① 应签收执行部门 **100% 完成 ECN 签收与执行反馈**；
     - ② 所有盘点出的非零存量（如在制 300 件、在途 1200 只纸箱）**100% 明确消化方式、责任人且状态更新为 `DISPOSED_COMPLETED`**；
     - ③ 执行期内提交的所有异常问题反馈（`issues`）**100% 处于 `RESOLVED` 闭环状态**。
     - 操作权限：仅限 **品质部 (QC) 审核员** 或 **副总经理** 调用结案，不满足任一条件时接口返回明确的拦截原因清单。

---

### 3. 第二层 · AI 辅助评估与风险提示 (`ai_assessor.py`) —— 核心必做（100% 可解释 + 支持人工修改复核）
> **铁律**：所有 AI 输出必须包含 `explanation`（推理依据）、`confidence`、`rule_references`（引用的制度条款或数据来源），且提供接口让业务人员执行 **`ACCEPT`（采纳）、`MODIFY`（修改后采纳）、`OVERRIDE`（驳回并手写意见）**，每次人工干预都写入留痕！

1. **自动归集存量与差异/缺漏校验 (`validate_and_aggregate_ecn`)**：
   - 自动从 WMS/ERP/MES 表中拉取该料号关联的原材料、采购在途、在制品、半成品、成品数量填入候选区。
   - **缺漏与合规校验**：
     - 针对《增加合格证变更.pdf》：自动检测出表头漏填 `客户`、`产品品号`、`客户料号`，并从正文 `"KT0469 三拓 圆型标签客供"` 中推理补全；检测出业务部有 `黄260/黑40` 在制品却未勾选 `库存消化方式` 与 `导入方式`。
     - 针对《纸箱变更.pdf》：自动从图纸提取客户 `"深圳山泽基业科技有限公司 (SAMZHE)"` 与供应商 `"三松包装"`；检测出成品库存 `"95，但未清点20"` 存在账实不清风险；检测出采购部已下单在制 `1200只` 未选消化方式；检测出采购价从 `4.93元` 涨至 `5.60元` (+13.59%) 且财务部漏签核！
2. **变更类型识别与动态路由推荐 (`recommend_workflow_routing`)**：
   - 自动识别变更类型（`规格`、`工艺`、`物料`、`标贴`、`包装`）及复杂度（`SIMPLE` vs `COMPLEX`）。
   - **制度规则驱动路由**：严格引用《YL-SL3-001》B/0 修订条款（*“变更中如有涉及到增加变更物料时需要通过财务评审”*）及第 5.3 条（*“采购部：如未涉及采购可不用；财务部：材料变更时需要进行成本核算”*），输出推荐流转的部门列表、串并行顺序，并逐一解释**为什么某个部门必审/免审**。
3. **四维风险评估与存量处置建议 (`generate_department_copilot`)**：
   - 自动计算并输出 4 个维度的风险等级（`LOW`/`MEDIUM`/`HIGH`）与量化计算过程：
     - **交期风险**：基于在途物料周期、产线重工工时计算交期影响天数；
     - **成本风险**：计算单价涨幅 × 订单量 + 旧料报废/返工损失（如 1200 只旧纸箱 × 4.93 元 = 5,916 元潜在呆滞成本）；
     - **质量与安规风险**：识别 REACH / RoHS / 耐破强度 / UL / CPR 认证影响及测试设备匹配度（如匹配公司现有“破裂强度试验机”、“垂直燃烧机”、“西克拉检测仪”）；
     - **物料齐套风险**：检查新增物料（如 `3304843` 标签、`3304911` 合格证）库存是否为 0。
   - 为每项存量自动推荐处置方案（`改作它用` / `搁置` / `报废` / `返工`）及建议责任人，供业务部一键采纳或人工修改。

---

### 4. 第三层 · 追溯、分析、配置化、脱敏与自然语言交互 (`traceability_config.py`)
1. **多维追溯与版本迭代树**：支持按 `customer`、`product_code`、时间区间查询历次 ECN 变更列表及产品版本演进树（如 `KT0469: V1.0 -> V1.1 -> V2.0`），输出每次变更的前后 Diff。
2. **统计分析报表 API**：输出客户变更频次排行、各类变更原因占比、产品版本迭代统计、累计变更成本影响报表。
3. **配置化引擎**：支持按工厂（`慈溪总部工厂` vs `印尼雅加达工厂`）、变更类型动态配置审批节点、必填字段、流转条件（如成本变动阈值 > 500 元强制触发财务总监加签）和通知对象。
4. **WMS/ERP 外部数据源自动取数接口**：提供标准连接器模拟实时同步库存并返回风险预警。
5. **对外单据与数据自动脱敏 (`mask_sensitive_data`)**：当 `desensitize=True` 或对外导出时，自动将客户全称（`"深圳山泽基业科技有限公司"` → `"深圳山***有限公司"`）、人员姓名（`"洪佳萍"` → `"洪*萍"`）、采购单价（`4.93` → `"***"` 或区间化）、客户料号按规则脱敏。
6. **自然语言交互查询 (`natural_language_query`)**：内置规则+语义解析器，支持直接输入如 `"查一下KT0469近半年改过几次、改了什么"`、`"山泽纸箱变更那单采购单价涨了多少、有哪些风险"`、`"统计各客户的变更频次"`，返回结构化答案 + 自然语言总结 + 关联单据引用。

---

### 5. 延伸方向 · 10 分创新加分闭环 (`supply_chain_sandbox.py`)
必须实现完整的 **“变更 → 上下游影响分析 → 物料齐套校验 → MES 排产工单重排与回退”** 闭环并有真实数据验证：
1. **上下游 BOM 传导影响分析 (`analyze_bom_propagation`)**：
   - 建立多层 BOM（原料铜丝/PE绝缘料/铝箔/外购包材 `3304843`/`3304911`/山泽纸箱 `BOX-SZ-380` → 半成品芯线/成缆裸线 → 成品网线/跳线 `KT0469` / `YL-CAT6-SZ380`）。
   - 输入变更料号，**向上追溯**受影响供应商（如“三松包装”）、采购订单（PO）、在途数量与交期；**向下识别**受影响的半成品、成品料号及待交付客户订单批次，输出完整传导路径图数据。
2. **物料齐套校验 (`check_material_kitting`)**：
   - 变更生效后，重新核对受影响工单的 BOM 需求量与当前可用库存、在制、采购在途，精准计算各工单的 **齐套率 (Kitting Rate %)** 与 **缺料清单 (Shortage List)**，并自动给出 **替代料 / 跨工单挪用 / 紧急催交建议**。
3. **MES 排产联动与人工确认/回退 (`simulate_schedule_reschedule` & `confirm_or_rollback_schedule`)**：
   - 使用甬联电子真实设备（`进口罗森泰串联机`、`高登成缆绞线机`、`护套外被机`、`成品包装贴标线`）与生产工单队列。
   - 当 ECN 触发（如等待新版三拓合格证到货或山泽纸箱切换、或旧品返工重贴标），自动重算工单排程与交期，输出 **重排前后对比指标**：
     - `delayed_orders_count`（延期订单数对比）
     - `line_utilization_diff`（产线/设备占用变化）
     - `switching_cost_rmb`（换线/返工切换成本）
     - `order_schedule_Comparison`（每个工单的原计划开始/结束时间 vs 新计划开始/结束时间）
   - **保留人工确认与一键回退 (`CONFIRM` / `ROLLBACK`)**，满足硬性可解释与人工干预要求！

---

## 三、 验收要求
1. 所有代码必须可直接运行，无语法错误，不依赖外部付费 API Key 即可跑通全部核心逻辑（可预留 LLM/VLM 接口适配器，默认使用确定性规则+启发式引擎保证离线 100% 稳定运行）。
2. 编写 `tests/test_pcic_backend.py` 并运行 `pytest`，确保所有模块、两张真实 PDF 变更单全流程、一票否决、人工修改复核 AI 建议、三条开放规则、脱敏、自然语言查询以及三项延伸加分闭环 **100% 测试通过**！
