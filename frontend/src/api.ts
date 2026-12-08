export type Data = Record<string, any>;
export type User = { id: number; name: string; username: string };
export type Lab = {
  id: number;
  code: string;
  name: string;
  roles: string[];
  labels: string[];
};
export type Session = { user: User | null; labs?: Lab[]; demo: boolean };
export type Row = Data & {
  id: string;
  title: string;
  code: string;
  state: string;
  version: number;
  kind: string;
};
export type Page<T> = {
  items: T[];
  total: number;
  page: number;
  limit: number;
};

function csrf() {
  return (
    document.cookie
      .split("; ")
      .find((item) => item.startsWith("csrftoken="))
      ?.split("=")[1] ?? ""
  );
}

export async function api<T>(
  path: string,
  data?: unknown,
  method?: string,
  key: string = crypto.randomUUID(),
): Promise<T> {
  const mutating = method ?? (data === undefined ? "GET" : "POST");
  const response = await fetch("/api/v1" + path, {
    method: mutating,
    headers:
      mutating === "GET"
        ? {}
        : {
            ...(data instanceof FormData
              ? {}
              : { "Content-Type": "application/json" }),
            "X-CSRFToken": csrf(),
            "Idempotency-Key": key,
          },
    body:
      data === undefined
        ? undefined
        : data instanceof FormData
          ? data
          : JSON.stringify(data),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const summary = Object.entries(error)
      .map(([field, value]) =>
        field === "detail" ? String(value) : [field, String(value)].join(" · "),
      )
      .join(" / ");
    throw new Error(
      summary ||
        (response.status === 403
          ? "请重新登录或检查授权。"
          : "操作失败，请稍后再试。"),
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const stateLabel: Record<string, string> = {
  draft: "草稿",
  submitted: "待复核",
  planned: "待采样",
  collected: "已采样",
  registered: "待接收",
  received: "已接收",
  rejected: "已拒收",
  retained: "留样中",
  disposed: "已处置",
  pending: "待处理",
  assigned: "已派工",
  running: "检验中",
  reviewed: "待批准",
  approved: "已批准",
  active: "有效",
  retired: "已停用",
  disabled: "已停用",
  open: "待结论",
  reopened: "待重审",
  concluded: "已批准",
  published: "已发布",
  withdrawn: "已撤回",
  done: "已完成",
  failed: "失败",
};

export const roles: Record<string, string> = {
  requester: "送检与采样",
  custodian: "样品管理员",
  analyst: "分析员",
  manager: "实验室负责人",
  reviewer: "技术复核",
  approver: "质量批准",
  admin: "系统与配置",
  it: "接口与运行",
  demo: "全功能演示",
};

export function badges(row: Data) {
  const state = row.state ?? row.status;
  if (row.held) return { label: "冻结", tone: "red" };
  if (row.data?.supersession_required && state === "published")
    return { label: "待撤回", tone: "red" };
  const label =
    row.kind === "order" && state === "submitted"
      ? "已提交"
      : (stateLabel[state] ?? state ?? "—");
  const tone = ["failed", "rejected", "withdrawn"].includes(state)
    ? "red"
    : [
          "approved",
          "received",
          "concluded",
          "published",
          "active",
          "done",
        ].includes(state)
      ? "green"
      : ["assigned", "submitted", "reviewed", "running", "planned"].includes(
            state,
          )
        ? "amber"
        : "slate";
  return { label, tone };
}

export function formatTime(value: unknown) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "Asia/Shanghai",
  }).format(new Date(String(value)));
}
