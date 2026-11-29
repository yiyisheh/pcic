// Domain constants aligned with backend/models.py, workflow_engine.py and seed.py

export const ROLES = [
  { dept: '业务部', actor: '小洪', desc: '发起变更·成品库存·商务处置' },
  { dept: '工程部', actor: '小陈', desc: '技术可行性·ECN 发布' },
  { dept: '计划部', actor: '小何', desc: '半成品库存·制程能力·排产' },
  { dept: '采购部', actor: '小任', desc: '材料报价·在途/在制物料' },
  { dept: '生产部', actor: '小胡', desc: '工模治具·首单图稿登记' },
  { dept: '品质部', actor: '小王', desc: '首检闭环·结案门禁放行' },
  { dept: '财务部', actor: '小孙', desc: '末位成本核算 (B/0 必审)' },
  { dept: '副总经理', actor: '小方', desc: '变更总负责人·最终核准' },
  { dept: '开发部', actor: '小金', desc: 'ECN 发行签核经办' },
  { dept: '系统管理员', actor: 'Admin', desc: '规则配置·数据同步' },
];

export const EXTRA_ROLES = [
  { dept: '仓库', actor: '小苏', desc: '库存隔离·报废过账·签收' },
  { dept: '财务总监', actor: '财务负责人', desc: '超阈值成本加签' },
];

export const ACTOR_DISPLAY = {
  洪佳萍: '小洪', 陈学文: '小陈', 何巧玲: '小何', 任巧利: '小任',
  胡高见: '小胡', 王工: '小王', 孙光阳: '小孙', 方总: '小方', 金海娣: '小金',
  演示仓管员: '小苏（仓管）', 仓管员: '小苏', 演示班组长: '小胡（班组长）',
  演示品质员: '小王（品质）', 演示工程员: '小陈（工程）', 演示副总: '小方（总负责人）',
};
export const DEPT_DISPLAY = {
  副总经理: '变更总负责人',
};
export const displayActor = (name) => (name ? (ACTOR_DISPLAY[name] || name) : '—');
export const displayDept = (dept) => (dept ? (DEPT_DISPLAY[dept] || dept) : '—');

export const DEPT_PERMISSIONS = {
  业务部: '专属界面：商务处理/费用承担会签、成品库存录入、涉客退回抄送',
  工程部: '专属界面：技术规格可行性评估、ECN 发行、切换条件触发登记',
  计划部: '专属界面：半成品库存、MES 排产重排确认 (CONFIRM) 与一键回退 (ROLLBACK)',
  采购部: '专属界面：材料重报价（改价联动财务重算 EXPIRED）、在途/在制物料核查',
  生产部: '专属界面：工模治具评估、首张适用工单图稿版本与执行凭证登记',
  品质部: '专属界面：检测设备核对、错版异常闭环解锁、三个 100% 结案门禁放行',
  财务部: '专属界面：B/0 末位会签锁定（前序全部通过后解锁）、成本重核',
  副总经理: '专属界面：变更总负责人终审核准、SLA 二级升级接收、排程确认',
  开发部: '专属界面：ECN 受控文件（包装规范/BOM）正式发行',
  仓库: '专属界面：材料仓盘点、实物隔离与报废过账凭证登记',
};

export const REVIEW_DEPTS = ['工程部', '业务部', '计划部', '生产部', '采购部', '品质部', '财务部'];
export const REVIEWERS = {
  工程部: '小陈', 业务部: '小洪', 计划部: '小何', 生产部: '小胡',
  采购部: '小任', 品质部: '小王', 财务部: '小孙', 财务总监: '财务负责人', 副总经理: '小方（总负责人）',
};

export const SIGNOFFS = ['业务', '采购', '计划', '生产', '仓库', '品管', '财务'];
export const SIGNOFF_DEPT = { 业务: '业务部', 采购: '采购部', 计划: '计划部', 生产: '生产部', 仓库: '仓库', 品管: '品质部', 财务: '财务部' };

export const STATES = {
  DRAFT: { label: '草稿/待校验', short: '草稿', color: 'slate', icon: 'edit' },
  INVENTORY_AND_EVALUATION: { label: '库存盘点与部门评估', short: '部门评估', color: 'blue', icon: 'users' },
  PENDING_FINAL_APPROVAL: { label: '待副总最终核准', short: '待核准', color: 'violet', icon: 'stamp' },
  REJECTED_RETURNED: { label: '一票否决退回', short: '否决退回', color: 'red', icon: 'xcircle' },
  ECN_RELEASED_SIGNING: { label: 'ECN发布与签收执行', short: '签收执行', color: 'amber', icon: 'send' },
  QUALITY_TRACKING: { label: '品质追踪', short: '品质追踪', color: 'cyan', icon: 'target' },
  CLOSED_ARCHIVED: { label: '结案归档', short: '已结案', color: 'green', icon: 'archive' },
};
export const STATE_ORDER = Object.keys(STATES);
export const MAIN_PATH = ['DRAFT', 'INVENTORY_AND_EVALUATION', 'PENDING_FINAL_APPROVAL', 'ECN_RELEASED_SIGNING', 'QUALITY_TRACKING', 'CLOSED_ARCHIVED'];

export const CHANGE_TYPES = ['规格', '工艺', '物料', '标贴', '包装'];
export const TRIGGERS = { CUSTOMER_REQ: '客户要求', TRIAL_ISSUE: '试产异常', MASS_PROD_ISSUE: '量产品质异常', REGULATION_REQ: '安规法规' };
export const TRIGGER_OPTIONS = ['客户要求', '试产异常', '量产品质异常', '安规法规'];
export const SCENARIOS = { IN_PRODUCTION: '生产中变更', REPEAT_ORDER: '返单变更' };
export const SWITCH_TYPES = { BY_ORDER: '按订单', BY_BATCH: '按批次', BY_DATE: '按时间' };
export const URGENCY = { NORMAL: '常规 (24h SLA)', URGENT: '紧急 (4h SLA)' };
export const DISPOSITION_METHODS = ['改作它用', '闲置', '搁置', '报废', '返工'];
export const DECISIONS = ['同意变更', '不同意判退', '与客户沟通后再通知变更'];
export const RELEASE_DOCS = ['包装规范', '品号信息', 'BOM'];

export const FACTORIES = { 'CIXI-HQ': '慈溪总部工厂', 'IDN-JKT': '印尼雅加达工厂' };

export const FIELD_LABELS = {
  ecn_id: 'ECN 编号', form_code: '表单编号', version: '单据版本', factory_id: '工厂', customer_id: '客户编码',
  customer_name: '客户', product_code: '产品品号', customer_part_no: '客户料号', apply_date: '申请日期',
  change_scenario: '变更场景', parent_ecn_id: '关联父 ECN', base_product_version: '原产品版本', product_version: '新产品版本',
  switch_condition_type: '切换条件类型', switch_condition_value: '切换条件值', change_trigger: '变更原因',
  change_types: '变更类别', before_change: '变更前状况', after_change: '变更后状况', attachments: '附件图纸',
  inventory_query: '四方库存查询', price_handling: '价格处理', cost_bearer: '费用承担', urgency: '紧急度',
  changed_material_codes: '变更物料', added_material_codes: '新增物料', order_qty: '订单量', status: '状态',
  feasibility_reviews: '可行性会签', final_approval: '最终核准', ecn_release: 'ECN 发行', dispositions: '存量处置',
  issues: '异常问题', ai_assessments: 'AI 评估', sla_events: 'SLA 事件', delegations: '代办授权',
  review_history: '会签历史', revision_history: '修订历史', required_signoffs: '通知签收部门', closed_at: '结案时间',
};

export const INVENTORY_GROUPS = [
  { key: 'finished_goods_sales', title: '成品', owner: '业务部', icon: 'box', fields: [
    ['in_transit_qty', '在途量', 'number'], ['wip_qty_total', '在制量', 'number'], ['wip_qty_detail', '在制明细', 'text'],
    ['stock_qty', '库存量', 'number'], ['stock_note', '库存备注', 'text'], ['pic_name', '担当', 'text']] },
  { key: 'semi_finished_pmc', title: '半成品 & 车间原料', owner: '计划部', icon: 'layers', fields: [
    ['wip_qty', '在制量', 'number'], ['stock_qty', '库存量', 'number'], ['pic_name', '担当', 'text']] },
  { key: 'material_warehouse', title: '材料 (仓库)', owner: '仓库/物料部', icon: 'database', fields: [
    ['material_name', '材料名称', 'text'], ['stock_qty', '库存量', 'number'], ['pic_name', '担当', 'text']] },
  { key: 'material_purchasing', title: '材料 (采购)', owner: '采购部', icon: 'truck', fields: [
    ['material_name', '材料名称', 'text'], ['in_transit_qty', '在途量', 'number'], ['ordered_wip_qty', '已下单在制量', 'number'],
    ['ordered_note', '下单备注', 'text'], ['pic_name', '担当', 'text']] },
];

export const INVENTORY_ITEM_LABELS = {
  'finished_goods_sales.in_transit_qty': '成品·在途量', 'finished_goods_sales.wip_qty_total': '成品·在制量',
  'finished_goods_sales.stock_qty': '成品·库存量', 'semi_finished_pmc.wip_qty': '半成品·在制量',
  'semi_finished_pmc.stock_qty': '半成品·库存量', 'material_warehouse.stock_qty': '材料(仓库)·库存量',
  'material_purchasing.in_transit_qty': '材料(采购)·在途量', 'material_purchasing.ordered_wip_qty': '材料(采购)·已下单在制量',
};

export const REVIEW_DETAIL_FIELDS = {
  业务部: [
    { key: 'inventory_disposition_method', label: '库存消化方式', type: 'select', options: ['改作它用', '闲置', '报废', '返工'] },
    { key: 'disposition_pic', label: '处置责任人', type: 'text' },
    { key: 'import_mode', label: '导入方式', type: 'select', options: ['自然导入', '立即导入', '按订单导入', '按批次导入'] },
    { key: 'order_no', label: '导入订单号', type: 'text' },
    { key: 'price_handling', label: '价格处理', type: 'select', options: ['维持原价', '重报'] },
    { key: 'cost_bearer', label: '费用承担', type: 'select', options: ['客户承担', '客户不承担', '公司承担', '双方分摊'] },
  ],
  工程部: [{ key: 'spec_updated', label: '规格书/规范需修订', type: 'bool' }],
  计划部: [{ key: 'capability_satisfied', label: '制程能力可满足', type: 'bool' }],
  生产部: [
    { key: 'tooling_status', label: '工模治具状态', type: 'select', options: ['设备工模可满足', '购置或维修后可满足', '新增工模设备'] },
    { key: 'estimated_rework_cost_rmb', label: '预估返工费用 (元)', type: 'number' },
  ],
  采购部: [
    { key: 'material_status', label: '材料可行性', type: 'select', options: ['现有材料可满足', '材料重新报价'] },
    { key: 'original_price', label: '原价 (元)', type: 'number' },
    { key: 'current_price', label: '现价 (元)', type: 'number' },
  ],
  品质部: [
    { key: 'quality_satisfied', label: '品质要求可满足', type: 'bool' },
    { key: 'test_equipment_satisfied', label: '检测设备可满足', type: 'bool' },
    { key: 'new_equipment_needed', label: '需新增量测设备', type: 'bool' },
  ],
  财务部: [{ key: 'cost_satisfied', label: '成本核算可满足', type: 'bool' }],
  财务总监: [{ key: 'cost_satisfied', label: '加签确认成本', type: 'bool' }],
};

export const DETAIL_LABELS = {
  inventory_disposition_method: '消化方式', disposition_pic: '处置责任人', import_mode: '导入方式', order_no: '订单号',
  natural_import_date: '自然导入日', price_handling: '价格处理', cost_bearer: '费用承担', capability_satisfied: '制程能力',
  tooling_status: '工模状态', estimated_rework_cost_rmb: '返工费用', material_status: '材料状态', material_name: '材料',
  original_price: '原价', current_price: '现价', price_note: '报价说明', price_unit: '单位', price_diff_pct: '涨幅%',
  quality_satisfied: '品质可满足', test_equipment_satisfied: '检测设备可满足', new_equipment_needed: '需新增设备',
  cost_satisfied: '成本可满足', note: '备注', ai_warning: 'AI 预警', spec_updated: '规格修订',
};

export const AUDIT_ACTIONS = {
  CREATED: ['创建草稿', 'plus', 'blue'], FIELDS_UPDATED: ['表单字段修改', 'edit', 'blue'], SUBMITTED: ['提交评估', 'send', 'blue'],
  INVENTORY_UPDATED: ['库存盘点更新', 'box', 'cyan'], DEPARTMENT_REVIEWED: ['部门可行性会签', 'users', 'cyan'],
  VETO: ['一票否决', 'xcircle', 'red'], READY_FOR_FINAL: ['送副总核准', 'stamp', 'violet'], REVIEW_REQUIRED: ['待会签', 'clock', 'amber'],
  RESUBMITTED: ['修订重提', 'refresh', 'orange'], SLA_CHECK: ['SLA 催办/升级', 'bell', 'amber'], TASK_DELEGATED: ['不在岗代办授权', 'user', 'amber'],
  FINAL_APPROVAL: ['副总最终核准', 'stamp', 'violet'], ECN_RELEASED: ['ECN 正式发行', 'send', 'green'], EFFECTIVE: ['登记实际生效', 'zap', 'green'],
  SIGNED_OFF: ['部门签收', 'check', 'green'], EXECUTION_FEEDBACK: ['执行反馈', 'message', 'green'], QUALITY_TRACKING: ['进入品质追踪', 'target', 'cyan'],
  DISPOSITION_UPDATED: ['存量处置', 'box', 'amber'], ISSUE_REPORTED: ['异常反馈', 'alert', 'red'], ISSUE_RESOLVED: ['异常闭环', 'check', 'green'],
  CLOSED: ['结案归档', 'archive', 'green'], AI_GENERATED: ['AI 评估生成', 'sparkles', 'violet'], AI_ACCEPT: ['一键采纳 AI', 'check', 'violet'],
  AI_MODIFY: ['修改后采纳 AI', 'edit', 'violet'], AI_OVERRIDE: ['驳回 AI 建议', 'xcircle', 'violet'], IMPORT_PDF: ['真实 PDF 导入', 'file', 'slate'],
  SEED_HISTORY: ['历史版本基线', 'history', 'slate'], SCHEDULE_SIMULATED: ['MES 排产模拟', 'play', 'cyan'],
  SCHEDULE_CONFIRMED: ['排程确认应用', 'check', 'green'], SCHEDULE_ROLLED_BACK: ['排程一键回退', 'rollback', 'orange'],
  FINANCE_REVIEW_EXPIRED: ['财务会签失效', 'history', 'orange'],
  AI_ACTION_DENIED: ['拦截 AI 越权操作', 'shield', 'red'],
  SWITCH_TRIGGERED: ['切换条件已触发', 'zap', 'blue'],
  EXECUTION_EVIDENCE: ['工单图稿与执行凭证', 'file', 'blue'],
  SEED_EXECUTION_DEMO: ['预置中评场景', 'play', 'cyan'],
};

export const WARNING_LABELS = {
  MISSING_HEADER: ['表头漏填', 'high'], MISSING_DISPOSITION: ['存量未选消化方式', 'high'], MISSING_IMPORT_MODE: ['未选导入方式', 'mid'],
  UNRECONCILED_STOCK: ['账实不清', 'high'], PURCHASE_WIP_NO_DISPOSITION: ['采购在制未处置', 'high'],
  FINANCE_SIGNATURE_MISSING: ['财务漏签核 (B/0)', 'high'], PURCHASE_PRICE_CHANGED: ['采购单价变动', 'mid'],
  CARTON_DIMENSION_ATTRIBUTES: ['核对外尺寸与制造尺寸', 'high'],
  INVENTORY_PENDING_CHECK: ['库存待盘点', 'mid'],
};

export const GATES = {
  SIGNOFF_AND_FEEDBACK: { title: '部门 100% 签收', sub: '应签收部门完成签收与执行反馈', icon: 'users' },
  DISPOSITION: { title: '非零存量 100% 处置', sub: '明确方式、责任人并 DISPOSED_COMPLETED', icon: 'box' },
  ISSUES: { title: '异常问题 100% 闭环', sub: '执行期异常全部 RESOLVED', icon: 'alert' },
};

export const RISKS = {
  delivery: { title: '交期风险', icon: 'clock' }, cost: { title: '成本风险', icon: 'dollar' },
  quality_compliance: { title: '质量与安规', icon: 'shield' }, material_kitting: { title: '物料齐套', icon: 'layers' },
};
export const LEVELS = { HIGH: ['高风险', 'red'], MEDIUM: ['中风险', 'amber'], LOW: ['低风险', 'green'] };

export const ITEMS = [
  { id: 'BOX-SZ-380', name: '山泽纸箱', kind: '外购包材' }, { id: '3304843', name: '三拓圆形标签', kind: '外购包材' },
  { id: '3304911', name: '三拓合格证', kind: '外购包材' }, { id: 'KT0469', name: '三拓跳线', kind: '成品' },
  { id: 'YL-CAT6-SZ380', name: '山泽网线', kind: '成品' }, { id: 'CABLE', name: '成缆裸线', kind: '半成品' },
  { id: 'CORE', name: '半成品芯线', kind: '半成品' }, { id: 'CU', name: '铜丝', kind: '原料' },
  { id: 'PE', name: 'PE绝缘料', kind: '原料' }, { id: 'AL', name: '铝箔', kind: '原料' },
  { id: 'BOX-SZ-380-ALT', name: '同规格候选纸箱', kind: '替代料' },
];

export const NLQ_PRESETS = [
  '查一下KT0469近半年改过几次、改了什么',
  '山泽纸箱变更那单采购单价涨了多少、有哪些风险',
  '统计各客户的变更频次',
  'KT0469 合格证变更的单价涨了多少、有什么风险',
  '查一下YL-CAT6-SZ380改过几次',
  '汇总当前所有变更单的未清存量与审批卡点',
  '汇总采购在制、库存待盘点和 SLA 逾期情况',
];

export const ECN_FORM_FIELDS = [
  'factory_id', 'customer_id', 'customer_name', 'product_code', 'customer_part_no', 'apply_date', 'change_scenario',
  'parent_ecn_id', 'base_product_version', 'product_version', 'switch_condition_type', 'switch_condition_value',
  'change_trigger', 'change_types', 'before_change', 'after_change', 'attachments', 'price_handling', 'cost_bearer',
  'urgency', 'changed_material_codes', 'added_material_codes', 'order_qty',
];

export const SEED = { CERTIFICATE: 'REAL-ECN-20261027-01', CARTON: 'REAL-ECN-20261007-02' };
