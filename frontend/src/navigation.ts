import {
  LayoutDashboard,
  Origami,
  FlaskConical,
  ShieldCheck,
  FileText,
  Boxes,
  BookOpenCheck,
  Sparkles,
  Settings,
  UsersRound,
  ScrollText,
  PenLine,
  Activity,
  ClipboardCheck,
} from "lucide-vue-next";
export const navigation = [
  {
    section: "菜单",
    groups: [
      {
        name: "工作台",
        icon: LayoutDashboard,
        pages: [
          ["dashboard", "我的待办"],
          ["exceptions", "异常待办"],
        ],
      },
      {
        name: "样品",
        icon: Origami,
        pages: [
          ["orders", "委托"],
          ["sampling", "采样"],
          ["samples", "接收"],
          ["flow", "分样与流转"],
          ["retention", "留样"],
        ],
      },
      {
        name: "检验",
        icon: FlaskConical,
        pages: [
          ["assignments", "派工"],
          ["worksheets", "工作表"],
          ["results", "结果"],
        ],
      },
      {
        name: "质量",
        icon: ShieldCheck,
        pages: [
          ["qc", "质控"],
          ["holds", "异常调查"],
          ["review", "复核与批准"],
        ],
      },
      {
        name: "报告",
        icon: FileText,
        pages: [
          ["batches", "批次结论"],
          ["reports", "COA"],
        ],
      },
      {
        name: "资源",
        icon: Boxes,
        pages: [
          ["qualification", "人员资格"],
          ["instrument", "仪器"],
          ["reagent", "试剂"],
        ],
      },
      {
        name: "标准",
        icon: BookOpenCheck,
        pages: [
          ["standards", "项目、方法与规格"],
          ["formulas", "公式"],
          ["templates", "模板"],
        ],
      },
    ],
  },
  {
    section: "工作区",
    groups: [
      {
        name: "知识库",
        icon: Sparkles,
        pages: [
          ["ask", "知识问答"],
          ["library", "文档管理"],
        ],
      },
    ],
  },
  {
    section: "系统",
    groups: [
      {
        name: "用户与权限",
        icon: UsersRound,
        pages: [["users", "用户与权限"]],
      },
      { name: "审计追踪", icon: ScrollText, pages: [["audit", "审计追踪"]] },
      { name: "签名配置", icon: PenLine, pages: [["rules", "签名配置"]] },
      {
        name: "配置与运行",
        icon: Activity,
        pages: [["operations", "配置与运行"]],
      },
      { name: "CSV 验证", icon: ClipboardCheck, pages: [["csv", "CSV 验证"]] },
    ],
  },
];
export const recordPages: Record<
  string,
  {
    kind: string;
    states?: string[];
    category?: string;
    filter?: string;
    create?: boolean;
  }
> = {
  orders: { kind: "order", create: true },
  sampling: { kind: "sampling" },
  samples: { kind: "sample" },
  flow: { kind: "sample" },
  retention: { kind: "sample", states: ["retained", "disposed"] },
  assignments: { kind: "test", states: ["pending", "assigned"] },
  worksheets: { kind: "test" },
  results: { kind: "test" },
  qc: { kind: "test" },
  holds: { kind: "test", filter: "held=1" },
  exceptions: { kind: "test", filter: "held=1" },
  review: { kind: "test", states: ["submitted", "reviewed", "approved"] },
  batches: { kind: "batch" },
  reports: { kind: "report" },
  qualification: { kind: "resource", category: "qualification", create: true },
  instrument: { kind: "resource", category: "instrument", create: true },
  reagent: { kind: "resource", category: "reagent", create: true },
  standards: { kind: "standard", create: true },
  formulas: { kind: "standard" },
  templates: { kind: "standard" },
};
export const systemIcon = Settings;
