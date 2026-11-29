# PCIC-repo 企业答疑与八条硬性验收准则 — 增量升级规格书 (PCIC_REPO_UPGRADE_SPEC.md)

请读取 `E:/work/PCIC-repo/README.md`、`E:/work/PCIC-repo/02-企业项目需求与验收研讨稿/物料与标准变更项目招标研讨稿.html`、`E:/work/PCIC-repo/03-第一份项目制作大纲/甬联生产变更智能协同系统-项目制作计划.html`、`E:/work/PCIC-repo/04-第二份从零制作大纲/甬联生产变更智能协同系统-从零制作第二份大纲.html`、`E:/work/PCIC-repo/06-开源机制与制造企业案例研究/PCIC-开源机制与制造企业案例研究.html`，并在**不破坏现有 18 项 `pytest` 测试和现有全部 API / 前端功能**的前提下，将 `PCIC-repo` 中驻场企业最新答疑补充与八条验收准则完整落地到 `e:\work\pcic` 的后端、前端与测试套件中：

## 1. 财务部“末位会签”硬约束 & 顺序流转控制（对应企业最新答疑 + ERPNext 状态转换机制）
- **企业最新答疑规则**：*“涉及财务成本核算时，财务必须在其他所有参与单位之后办理，不能同步会签。依赖未完成时不能提前签；涉及金额或用量的上游意见变化时重新核算。”*
- **后端实现 (`backend/workflow_engine.py`)**：
  1. 在 `submit_department_review` 中，当 `department == "财务部"` 且 `approved == True` 时：检查当前 ECN 除 `财务部` 以外的所有 `required=True` 必审部门（如工程部、业务部、计划部、生产部、采购部、品质部），若存在任何必审部门尚未 `APPROVED`（例如处于 `PENDING` 或 `EXPIRED`），**必须抛出 HTTP 400 / ValueError 阻断签核**，错误消息明确列出尚未完成的前序必审部门名称（例如：`财务末位会签约束：前序必审部门 [采购部, 品质部] 尚未完成会签，财务部不能提前签核`）。（注：财务部若选择一票否决 `approved=False` 可不受此限，或同样要求前序完成后办理，请确保单元测试覆盖“前序未完尝试财务同意签核被后端拒绝”的用例）。
  2. 当财务部已经签核 `APPROVED`，而上游部门（如采购部、业务部、仓库） subsequently 修改了库存数量、采购原价/现价、或重新提交了涉及金额/用量的评估意见时，自动将财务部的已签核状态重置为 `EXPIRED`（需重新核算），并写入审计日志。
- **前端体现 (`frontend/assets/js/views/ecn.js`)**：
  - 在七方会签矩阵中，为「财务部」节点标注醒目的 `末位核算节点（需前序必审部门全部通过后解锁）` 标签，并显示当前前序部门完成进度（如 `前序 5/6 已完成`）。

## 2. 谁能发起 & 非销售发起的退回接收路径（对应企业最新答疑）
- **企业最新答疑规则**：*“所有单位都有可能发起申请，主要由销售发起……销售发起由销售接收；非销售发起退实际发起人，涉客时通知销售。”*
- **后端与前端实现**：
  - 支持销售/业务部以外的单位（如工程部、品质部、生产部）发起内部变更或技术变更。
  - 当触发一票否决退回 (`REJECTED_RETURNED`) 时，在 ECN 对象与审计日志中明确记录 `returned_to_actor`（原发起人）、`returned_to_department`（原发起部门）以及 `notify_sales_on_return`（若非销售/业务部发起且涉及客户，同时通知业务部）。
  - 在前端工作台和变更单详情页清晰展示“退回接收人/部门 & 涉客抄送业务部”标识，以及支持非销售角色在新建弹窗发起变更。

## 3. 纸箱样单“外尺寸 vs 制造尺寸”属性防呆 & 存量三态（空白 / 待查 / 零）精准区分
- **企业样单深度细节 (`backend/ai_assessor.py` & `backend/seed.py`)**：
  1. **纸箱尺寸语义区分**：在 `REAL-ECN-20261007-02`（山泽纸箱变更）的 AI 缺漏与差异校验 (`validation`) 中，明确输出一条带页码与属性引用的高价值校验项：
     - **提示内容**：`第1页载明外尺寸 380×380×280 mm 保持不变（仅印刷与五层瓦楞耐破/边压强度变更）；第4页展开图所列 370×370×270 mm 为【制造尺寸/内折尺寸】，二者属性不同，切勿误判为外箱尺寸变小，请工程部与生产部核对受控图稿属性。`
  2. **空白 (`BLANK`) / 待查 (`PENDING_CHECK`) / 零 (`CONFIRMED_ZERO`) 三态区分**：
     - 在四方库存查询数据与 AI 校验中，明确区分“经盘点确认为 0”（如《增加合格证变更》成品库存写了 `0`，状态标记为 `CONFIRMED_ZERO`）与“纸质单留空未填”（如《增加合格证变更》的半成品、仓库、采购栏空白，状态标记为 `PENDING_CHECK / 待盘点核实`，不能默认当作已确认零库存），以及“账实存疑”（如《纸箱变更》成品库存 `95，但未清点20`，加上**线边余料 / 隔离冻结量**核查提示）。
  3. **旧料“三个决定”切换计划**：在存量处置与切换条件中体现“①停止补购旧料、②开始采购新料、③首张适用工单领用新料”三步控制点。

## 4. 签字后的“三种时钟”与“只隔离未报废 / 已签收仍用旧图”闭环阻断（对应中评核心演示场景）
- **企业核心痛点**：*“员工签完字后仍可能忘记换版（车间已签收但首张工单仍引用旧图），已经决定报废的物料可能只移入隔离区而未完成实物报废与库存过账。”*
- **后端与种子数据强化 (`backend/workflow_engine.py`, `backend/seed.py`)**：
  1. **报废/处置多阶段状态与差额核对**：存量处置项支持精细状态：`PENDING`（待处置）、`ISOLATED`（已移入隔离区，但未实物报废/未过账）、`PARTIAL_DISPOSED`（部分处置，如批准报废 10 只、仅完成 6 只实物凭证，剩余 4 只未清）、`DISPOSED_COMPLETED`（实物处置+库存凭证 100% 核平），并在 disposition 条目上支持记录 `approved_qty`、`completed_qty`、`remaining_qty`、`isolation_location`、`voucher_no`（处置/过账凭证号）。
  2. **结案门禁精准拦截**：在 `get_closure_gate_status` 和 `close_ecn` 中，若任何非零存量处于 `ISOLATED`（仅隔离未报废）或 `PARTIAL_DISPOSED`（部分报废余额未清，或 `remaining_qty > 0`），**严禁结案**，并在阻塞原因中精确指出：`批次/物料、已批数量、已完成数量、未清差额 (remaining_qty) 及主责人`。
  3. **三种时钟区分 (`clock_category`)**：在 SLA 与执行看板中展示三种时钟状态：
     - `APPROVAL_WAIT`（等待部门审批处理时长）
     - `APPROVED_CONSUMING_OLD_STOCK`（获准等待旧料自然消耗期，如旧箱预计还需使用 1 个月，期间标记为“合理等待旧料耗尽/待复核”，不计为员工执行逾期）
     - `EXECUTION_AFTER_TRIGGER`（满足切换条件触发后现场执行时长，超时未换版或错用旧图则高亮红色逾期/错版报警）。
  4. **内置中评 S 级一键演示场景 / 种子单（或预置状态）**：确保在系统中能一键演示或直接查看 `PCIC-repo` 要求的中评首演名场面：**“纸箱单或模拟执行单：部门已签收，但①车间首张工单错用旧图触发异常待纠正、②旧料仅移入隔离区（或报废 10 只仅完成 6 只，差 4 只未清），导致品质部点击结案时被硬性阻断并精确列出差额与责任人；补齐凭证与整改闭环后品质部成功结案”**！

## 5. AI 权限边界（OPA 策略原则）与“八条硬性验收准则”证据台账视图
- **AI 权限边界硬拦截**：若请求头 `X-Actor` 或 `X-Department` 标识为 AI 模型（如 `X-Actor: AI-Copilot` 或 `X-Department: AI`）尝试调用审批 (`/reviews`)、副总核准 (`/final-approval`)、发布 (`/release`)、存量处置确认 (`/dispositions`) 或结案 (`/close`) 接口，后端直接返回 `HTTP 403 Forbidden`（`AI 能力边界拦截：AI 仅可生成评估草稿，无权代批、报废或结案`），并记录安全审计事件。
- **新增「验收准则 & 案例对标」API 与前端专区（或集成在工作台/配置页）**：
  - 提供 `GET /api/acceptance-criteria` 接口（及前端展示面板），实时输出 `PCIC-repo` 中的 **「团队八条固定验收准则」实时自检状态与可复现证据链**，以及 **「Teradyne（区分核准/应切换/实际切换三时点）、航盛电子（设计BOM与制造BOM联动）、ERPNext（财务末位状态转换 & 多笔库存移动凭证）、OPA（AI 权限解耦拦截）」** 四大开源机制与制造企业案例在本系统中的落地点对照表，方便评委在路演时直接点击查看并现场触发验证！

## 6. 交付与验证要求
1. 更新后端代码、前端视图与测试文件 `tests/test_pcic_backend.py`。
2. 在 `tests/test_pcic_backend.py` 中新增专项测试，覆盖：
   - 前序必审部门未完成时，财务部尝试提前签核被拒绝；前序完成后财务签核通过；上游修改价格/数量后财务意见自动 `EXPIRED`。
   - 非销售发起（如工程部发起）被一票否决后，退回给原发起人并标记涉客通知业务部。
   - 纸箱单 AI 校验精准输出第 1 页外尺寸 `380×380×280mm` vs 第 4 页制造尺寸 `370×370×270mm` 属性防呆提示，以及库存三态（`CONFIRMED_ZERO` vs `PENDING_CHECK`）。
   - 存量仅移入隔离区 (`ISOLATED`) 或部分报废 (`approved_qty=10, completed_qty=6`) 时，品质部结案被阻断并指出差额 `4`；补齐全部 `10` 只凭证并关闭错版异常后成功结案。
   - AI 身份 (`X-Department: AI`) 尝试代批或结案被 `403` 硬性拦截。
   - `GET /api/acceptance-criteria` 返回八条硬性验收准则与四大案例对标证据。
3. 运行 `pytest` 确保全部测试（原有 18 项 + 新增专项测试）100% 绿灯通过，并检查前端 JS 语法 (`node --check`) 无误。

---

## 7. 真实 AI 接口 (`deepseek-flash` / Codex CLI) 与真实受控模板导入导出 (`.xlsx` / `.pdf` / `.docx` / `.csv`) 升级落地

### 7.1 多引擎 AI 架构 (`backend/llm_client.py`)
1. **生产与开发双轨引擎**：
   - **开发验证阶段**：支持 `PCIC_AI_PROVIDER=codex` 调用本地已登录的 Codex CLI 进行 JSON 结构化推理验证，零 API Token 消耗。
   - **生产运行阶段**：默认启用 `PCIC_AI_PROVIDER=deepseek`，调用 DeepSeek 官方 API (`https://api.deepseek.com/chat/completions`) 的 **`deepseek-flash`** 模型（带 `reasoning_content` 推理链摘要与 `response_format={"type": "json_object"}` 结构化输出）。
   - **自动化测试保护**：在 `pytest` 环境下默认启用确定性规则引擎（除非设置 `PCIC_FORCE_LIVE_AI=1`），确保 44 项全链路回归测试高速、稳定、零 Token 消耗。
2. **四大 AI 实时赋能场景（遵循“硬规则兜底 + 真 AI 推理 + 人工清醒复核”）**：
   - **状态与连通性管理 (`GET /api/ai/status`, `POST /api/ai/config`)**：支持在线切换 `deepseek` / `codex` / `deterministic` 并一键实测 `deepseek-flash` 连通性。
   - **自由文本/邮件/通知智能提取建单 (`POST /api/ai/extract-form`)**：将非结构化客户变更通知自动提取为 `YL-RD4-001` 结构化草稿字段与四方库存数据。
   - **三类 AI 评估深度洞察 (`POST /api/ecns/{id}/assessments/{validation|routing|copilot}`)**：在锁定 `YL-SL3-001 B/0` 财务末位必审、库存算术与尺寸防呆硬规则的基础上，由 `deepseek-flash` 生成 `ai_engine.ai_insight` 与 `risk_insights` 深度风险洞察。
   - **全局自然语言业务洞察 (`POST /api/nlq`)**：在保留高频意图精准匹配的基础上，支持用 `deepseek-flash` 针对全库 ECN 审批卡点、未清存量、供应商与 BOM 进行跨单汇总问答（`AI_INSIGHT`），并在 `desensitize=true` 时对上下文与输出执行双向脱敏掩码。

### 7.2 真实《YL-RD4-001》受控模板与多格式导入导出引擎 (`backend/template_io.py` & `templates/`)
1. **真实物理 `.xlsx` 模板库 (`templates/`)**：
   - `YL-RD4-001_工程变更申请通知单_标准空白模板.xlsx`（含 Sheet1 仿真受控申请单 + 下拉数据验证 + 四方库存三态盘点区、Sheet2 批量导入横向表头、Sheet3 填写规范与 `YL-SL3-001` 制度说明）。
   - `ERP_返单变更导出_三拓KT0469_V2.1.xlsx`（三拓 `KT0469` 返单真实 `.xlsx` 样表）。
   - `客户变更通知单_山泽基业_SZ380纸箱.xlsx`（山泽 `380×380×280` 纸箱变更真实 `.xlsx` 样表）。
   - 同时挂载仓库内 2 份真实扫描样单 PDF（`工程变更申请(ECR)通知(ECN)-增加合格证变更.pdf`、`工程变更申请(ECR)通知(ECN)-纸箱变更.pdf`）。
2. **多格式文件导入与受控归档导出 API**：
   - `GET /api/templates` & `GET /api/templates/{id}/download` & `POST /api/templates/{id}/parse`：真实模板列表、物理文件下载与服务端一键解析。
   - `POST /api/ecns/import-file`：支持上传 `.xlsx`（二维表单/横向表/键值表）、`.pdf`（`pdfplumber` 文本与表格提取 + 样单转录）、`.docx`（Word 段落与表格）、`.csv`、`.tsv`、`.txt`、`.json`，融合规则提取与 `deepseek-flash` 智能补全，自动留存 `source_evidence` 原表快照与四方库存三态。
   - `GET /api/ecns/{id}/export-xlsx`：使用 `openpyxl` 导出带完整表头、变更前后对比、四方库存三态、七方会签、总负责人核准、开发部发行、七单位签收与存量处置凭证的双 Sheet 标准可打印 `.xlsx` 工作簿（支持 `?desensitize=true` 对外脱敏）。
