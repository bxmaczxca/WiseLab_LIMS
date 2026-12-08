# WiseLab-LIMS 场景与验收追溯

业务基线为项目知识库中的制药版需求 V0.2。界面参考该目录中的 V3.0 HTML，审计展示字段来自同工作区中的审计表，签名动作配置来自样图。这些内部附件保留在本地知识库。

| 场景 | 规则 | 界面与 API | 验收 |
| --- | --- | --- | --- |
| S1 委托 | R1、R5、R17 | 样品 / 委托 · records/order、submit_order | 提交冻结当时标准，重试只生成一套记录 |
| S2 采样 | R1、R5 | 样品 / 采样 · collect、reschedule | 时间窗补充原因，样品生成唯一编号 |
| S3 接收与标签 | R1、R2 | 样品 / 接收 · receive、reject、exception_receive、label | 拒收拦截派工，特批独立签署 |
| S4 谱系与流转 | R3 | 样品 / 分样与流转 · split、composite、transfer | 余额守恒、谱系可追溯、双人交接 |
| S5 派工 | R4、R5 | 检验 / 派工 · assign、start | 方法资格、仪器、试剂两次校验 |
| S6 原始记录及结果 | R6–R8、R18 | 检验 / 结果 · submit_result、bulk-results、attachments | 修约正确，原值与修订值并存，原文件可下载 |
| S7 质控与异常 | R9、R10 | 质量 / 异常调查 · record_qc、open_hold、close_hold、authorize_retest、adopt_retest | 独立冻结，复测独立记录，关闭一个原因不放开其他冻结 |
| S8 复核与批准 | R11–R13 | 质量 / 复核与批准 · review_audit、review_result、approve_result | 禁止自审，旧版本被拒、独立签署 |
| S9 批次和 COA | R14、R15 | 报告 / COA · conclude、publish_report、withdraw_report、revise_report | 缺检拦截，历史签名与版本保留 |
| S10 留样与处置 | R16 | 样品 / 留样 · retain、dispose | 未到期、无余量与存在冻结时阻断 |
| S11 标准与配置 | R7、R8、R19 | 标准、签名配置 · activate_standard、retire_standard、revise_standard | 原版本可读，独立审批，更新不影响已委托任务 |
| S12 仪器、人员和试剂 | R4 | 资源 · records/resource、renew_resource、disable_resource | 过期与停用资源拦截。库存流水扩展留待试点 |
| S13 制药专题 | R4、R7–R10、R18 | 第三阶段扩展稳定性、环境、微生物、用水、清洁验证 | 按现场批准方法和专题样例验收 |
| S14 仪器/CDS | R17、R18 | 首版支持上传原始记录，真实采集在第三阶段 | 以现场格式、重传和来源文件验证 |
| S15 ERP/MES/QMS | R15、R17 | 第三阶段真实连接器 | 双方按接口契约对账，检验结论与产品放行分离 |
| S16 权限、签名与审计 | R11–R13 | 用户、签名、审计 · session、users、delegations、audit | 岗位、对象、代理有效期及下载权限检查 |
| S17 查询、运行与恢复 | R13、R17、R19 | 筛选、导出、后台作业；完整试点运行验收在第三阶段 | 导出与查询同权限，保留失败状态与重试证据 |
| S18 CSV 验证 | R20 | 系统 / CSV 验证空白页 | 仅显示标题，由项目独立安排上线验证 |
| S19 负例与竞争 | R2、R4、R9–R14、R17 | 通用版本检查和幂等 | 拒收、过期、未闭合冻结、自审、旧版本、撤回分别验证 |
| S20 委外和客户查询 | R11、R15 | 第三阶段按试点角色与访问范围扩展 | 外部委托、访问边界和报告发送单独验收 |
| 内网知识库 | 文档版本与访问权限 | 工作区 / 知识问答和文档管理 · knowledge | 草稿不可检索、撤回无引用、模型故障降级 |

设计参考：[SENAITE 样品状态定义](https://github.com/senaite/senaite.core/blob/2.x/src/senaite/core/profiles/default/workflows/senaite_sample_workflow/definition.xml)、[SENAITE 发布记录](https://github.com/senaite/senaite.core/releases)、[LabWare 数据治理和 AI 案例](https://www.labware.com/blog/exploring-ai-for-water-quality-analysis-labware-in-action-at-wetterskip-fryslan)。业务代码和 UI 按本项目基线独立实现。
