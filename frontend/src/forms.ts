export type Field = {
  key: string;
  label: string;
  type?: string;
  required?: boolean;
  value?: unknown;
  options?: { value: string | number; label: string }[];
};
const f = (
  key: string,
  label: string,
  type = "text",
  value?: unknown,
  required = true,
): Field => ({ key, label, type, value, required });
const now = () => {
  const date = new Date();
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
};
export function standardFields(): Field[] {
  return [
    f("item", "检验项目"),
    f("method", "方法编号"),
    f("unit", "单位", "text", "%"),
    f("lower", "下限", "decimal"),
    f("upper", "上限", "decimal"),
    f("factor", "计算系数", "decimal", "1"),
    f("offset", "偏移量", "decimal", "0"),
    f("places", "小数位数", "number", 2),
    {
      key: "basis",
      label: "判定依据",
      type: "select",
      value: "rounded",
      options: [
        { value: "rounded", label: "修约后" },
        { value: "raw", label: "修约前" },
      ],
    },
    f("template", "报告模板编号", "text", "COA-01"),
    f("report_title", "报告标题", "text", "", false),
    f("report_note", "报告附注", "textarea", "", false),
  ];
}
export function fieldsFor(key: string): Field[] {
  switch (key) {
    case "new:order":
      return [
        f("title", "委托名称"),
        f("material", "物料名称"),
        f("lot", "批号"),
        f("location", "采样位置"),
        f("sample_count", "样品份数", "number", 1),
        f("scheduled_at", "计划采样时间", "datetime-local", now()),
        f("sample_until", "采样截止时间", "datetime-local", now()),
        f("standard_ids", "必检标准", "multiple"),
      ];
    case "new:standard":
      return [f("title", "标准名称"), ...standardFields()];
    case "new:resource":
      return [
        f("title", "资源名称"),
        f("category", "资源类别", "select"),
        f("valid_until", "有效期至", "datetime-local"),
        f("user_id", "适用分析员", "select"),
        f("method", "适用方法编号"),
      ];
    case "collect":
      return [
        f("quantity", "采样数量", "decimal"),
        f("unit", "单位", "text", "g"),
        f("container", "采样容器"),
        f("collected_at", "实际采样时间", "datetime-local", now()),
      ];
    case "reschedule":
      return [
        f("scheduled_at", "计划采样时间", "datetime-local", now()),
        f("sample_until", "采样截止时间", "datetime-local", now()),
      ];
    case "receive":
      return [
        f("location", "存放位置"),
        f("condition", "数量、外观、容器及交接检查", "textarea"),
        f("acceptable", "确认接收条件符合要求", "checkbox", false),
      ];
    case "split":
      return [f("title", "子样名称"), f("quantity", "分取数量", "decimal")];
    case "composite":
      return [
        f("title", "合并样品名称"),
        f("quantity", "本样品分取数量", "decimal"),
        f("other_sample", "另一来源样品", "select"),
        f("other_quantity", "另一来源分取数量", "decimal"),
      ];
    case "transfer":
      return [f("location", "交接目的地")];
    case "retain":
      return [f("retain_until", "留样截止时间", "datetime-local")];
    case "reprint":
      return [f("copies", "标签份数", "number", 1)];
    case "assign":
      return [
        f("user_id", "分析员", "select"),
        f("qualification", "人员资格", "select"),
        f("instrument", "仪器", "select"),
        f("reagent", "试剂", "select"),
      ];
    case "submit_result":
    case "correct_result":
      return [
        f("value", "原始结果"),
        f("notes", "原始记录", "textarea"),
        f("oot", "记录趋势异常", "checkbox", false, false),
      ];
    case "record_qc":
      return [
        {
          ...f("passed", "质控结论", "select"),
          options: [
            { value: "true", label: "合格" },
            { value: "false", label: "不合格" },
          ],
        },
        f("notes", "质控依据", "textarea"),
      ];
    case "open_hold":
      return [
        {
          ...f("code", "调查类型", "select"),
          options: ["OOS", "OOT", "QC", "DEVIATION"].map((v) => ({
            value: v,
            label: v,
          })),
        },
      ];
    case "close_hold":
      return [f("hold_id", "冻结原因", "select")];
    case "adopt_retest":
      return [f("retest_id", "已批准的复测", "select")];
    case "revise_standard":
      return standardFields();
    case "renew_resource":
      return [f("valid_until", "有效期至", "datetime-local")];
    default:
      return [];
  }
}
