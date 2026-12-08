<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  ArrowDownToLine,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Plus,
  Search,
} from "lucide-vue-next";
import ActionForm from "./ActionForm.vue";
import {
  api,
  badges,
  formatTime,
  stateLabel,
  type Data,
  type Row,
  type Page,
} from "./api";
import { fieldsFor, type Field } from "./forms";
import { recordPages } from "./navigation";
const props = defineProps<{
  base: string;
  page: string;
  title: string;
  initial: string;
  roles: string[];
  userId: number;
}>();
const cfg = computed(() => recordPages[props.page]);
const rows = ref<Row[]>([]);
const offset = ref(1);
const total = ref(0);
const search = ref("");
const state = ref("");
const item = ref<Row>();
const active = ref("记录");
const audit = ref<Data[]>([]);
const error = ref("");
const busy = ref(false);
const notice = ref("");
const modal = ref<{
  label: string;
  fields: Field[];
  save: (data: Data, key: string) => Promise<void>;
}>();
const has = (...r: string[]) => r.some((role) => props.roles.includes(role));
const canCreate = computed(
  () =>
    cfg.value.create &&
    (cfg.value.kind === "order"
      ? has("requester", "manager")
      : cfg.value.kind === "standard"
        ? has("admin")
        : has("manager", "admin")),
);
const newLabel = computed(
  () =>
    ({ order: "新建委托", standard: "新建标准", resource: "新增资源" })[
      cfg.value.kind
    ] || "新建",
);
const tabs = ["记录", "版本", "原始文件", "签名", "审计追踪"];
const labels: Record<string, string> = {
  material: "物料",
  lot: "批号",
  quantity: "样品余量",
  unit: "单位",
  location: "位置",
  container: "容器",
  scheduled_at: "计划采样",
  sample_until: "采样截止",
  collected_at: "实际采样",
  retain_until: "留样截止",
  edition: "文档版本",
  sample_count: "样品份数",
  original: "原始结果",
  result: "计算结果",
  notes: "原始记录",
  qc: "质控通过",
  qc_note: "质控依据",
  disposition: "检验判定",
  conclusion: "批次结论",
  lower: "规格下限",
  upper: "规格上限",
  method: "方法编号",
  item: "检验项目",
  factor: "计算系数",
  offset: "偏移量",
  places: "精度",
  basis: "判定依据",
  template: "报告模板",
  report_title: "报告标题",
  report_note: "报告附注",
  valid_until: "有效期至",
  receipt_reason: "接收备注",
  disposal_reason: "处置原因",
  withdrawn_reason: "撤回原因",
};
const displayed = computed(() =>
  Object.entries(labels).flatMap(([key, label]) => {
    const value = item.value?.data?.[key];
    if (value == null || value === "") return [];
    return [
      {
        label,
        value: /_at$|_until$/.test(key)
          ? formatTime(value)
          : value === true
            ? "是"
            : value === false
              ? "否"
              : ((
                  {
                    pass: "合格",
                    fail: "不合格",
                    pending: "待判定",
                    raw: "修约前",
                    rounded: "修约后",
                  } as Data
                )[String(value)] ?? value),
      },
    ];
  }),
);
const url = (end: string) => props.base + end;
const fileUrl = (end: string) => "/api/v1" + url(end);
function showError(e: unknown) {
  error.value = (e as Error).message;
}
async function findRecords(kind: string, q = "") {
  return (await api<Page<Row>>(url("/records/" + kind + "/?limit=100&" + q)))
    .items;
}
const options = (r: Data[]) =>
  r.map((row) => ({ value: row.id, label: [row.code, row.title].join(" · ") }));
async function load() {
  busy.value = true;
  error.value = "";
  const params = new URLSearchParams(cfg.value.filter ?? "");
  params.set("q", search.value);
  params.set("page", String(offset.value));
  if (state.value) params.set("state", state.value);
  if (cfg.value.states) params.set("states", cfg.value.states.join(","));
  if (cfg.value.category) params.set("category", cfg.value.category);
  try {
    const data = await api<Page<Row>>(
      url("/records/" + cfg.value.kind + "/?" + params),
    );
    rows.value = data.items;
    total.value = data.total;
  } catch (e) {
    showError(e);
  } finally {
    busy.value = false;
  }
}
async function inspect(id: string, tab = "记录") {
  try {
    item.value = await api<Row>(url("/record/" + id + "/"));
    active.value = tab;
    audit.value = [];
    error.value = "";
  } catch (e) {
    showError(e);
  }
}
onMounted(async () => {
  await load();
  if (props.initial) await inspect(props.initial);
});
async function showTab(tab: string) {
  active.value = tab;
  if (tab === "审计追踪" && item.value) {
    try {
      audit.value = (
        await api<Page<Data>>(url("/audit/?object_id=" + item.value.id))
      ).items;
    } catch (e) {
      showError(e);
    }
  }
}
async function prompt(
  key: string,
  label: string,
  signed = false,
  reason = false,
) {
  try {
    const target = item.value;
    const fields = fieldsFor(key);
    const byKey = Object.fromEntries(fields.map((f) => [f.key, f]));
    if (byKey.standard_ids)
      byKey.standard_ids.options = options(
        await findRecords("standard", "state=active"),
      );
    if (
      byKey.user_id &&
      cfg.value.category !== "instrument" &&
      cfg.value.category !== "reagent"
    ) {
      const response = await api<Data>(url("/users/"));
      byKey.user_id.options = response.items
        .filter((u: Data) => u.role === "analyst" && u.enabled)
        .map((u: Data) => ({ value: u.id, label: u.name || u.username }));
    }
    if (byKey.category) {
      byKey.category.options = [
        { value: "qualification", label: "人员资格" },
        { value: "instrument", label: "仪器" },
        { value: "reagent", label: "试剂" },
      ];
      byKey.category.value = cfg.value.category;
    }
    if (byKey.qualification) {
      const available = await findRecords("resource", "state=active");
      for (const key of ["qualification", "instrument", "reagent"])
        byKey[key].options = options(
          available.filter((r) => r.data.category === key),
        );
    }
    if (byKey.other_sample)
      byKey.other_sample.options = options(
        (await findRecords("sample", "state=received")).filter(
          (r) =>
            r.id !== target?.id && r.data.batch_id === target?.data.batch_id,
        ),
      );
    if (byKey.retest_id)
      byKey.retest_id.options = options(
        (await findRecords("test", "state=approved")).filter(
          (r) => r.data.retest_of === target?.id,
        ),
      );
    if (byKey.hold_id)
      byKey.hold_id.options = (target?.holds ?? [])
        .filter((h: Data) => !h.closed_at)
        .map((h: Data) => ({ value: h.id, label: h.code + " · " + h.reason }));
    if (key === "revise_standard" && target)
      fields.forEach((f) => {
        f.value = target.data[f.key] ?? f.value;
      });
    if (reason || signed || key === "collect")
      fields.push({
        key: "reason",
        label: key === "collect" ? "超出时间窗的原因" : "操作备注",
        type: "textarea",
        required: reason,
      });
    if (signed)
      fields.push({
        key: "password",
        label: "确认本人账号密码",
        type: "password",
        required: true,
      });
    const creating = key.startsWith("new:");
    modal.value = {
      label,
      fields,
      save: async (body, requestKey) => {
        if (!creating) body.version = target?.version;
        const result = await api<Data>(
          url(
            creating
              ? "/records/" + key.slice(4) + "/"
              : "/record/" + target?.id + "/actions/" + key + "/",
          ),
          body,
          undefined,
          requestKey,
        );
        if (key === "reprint")
          notice.value = "重打已登记，可在详情页打开标签。";
        else
          notice.value = result.pending_signature
            ? "签署已记录，等待下一位签署人。"
            : "操作已完成。";
        await load();
        await inspect(result.id);
      },
    };
  } catch (e) {
    showError(e);
  }
}
async function bulk() {
  try {
    const tests = await findRecords("test", "state=running&mine=1");
    if (!tests.length) throw new Error("当前账号暂无可录入的在检任务。");
    modal.value = {
      label: "批量录入结果",
      fields: [
        {
          key: "results",
          label: "每行填写：检验编号、原始结果、原始记录（制表符分隔）",
          type: "textarea",
          required: true,
        },
        {
          key: "list",
          label: "可录入检验编号",
          type: "textarea",
          value: tests.map((t) => t.code + " " + t.title).join("\n"),
        },
      ],
      save: async (body, key) => {
        const results = String(body.results)
          .trim()
          .split(/\r?\n/)
          .map((line) => {
            const [code, value, ...notes] = line.split("\t");
            const test = tests.find((t) => t.code === code.trim());
            if (!test || !value || !notes.length)
              throw new Error("请检查编号和每行的三列内容。");
            return {
              id: test.id,
              version: test.version,
              value,
              notes: notes.join("\t"),
            };
          });
        await api(url("/bulk-results/"), { results }, undefined, key);
        notice.value = "批量结果已提交。";
        await load();
      },
    };
  } catch (e) {
    showError(e);
  }
}
async function attach(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0],
    target = item.value;
  if (!file || !target) return;
  const form = new FormData();
  form.append("file", file);
  form.append("version", String(target.version));
  try {
    await api(url("/record/" + target.id + "/attachments/"), form);
    await inspect(target.id, "原始文件");
  } catch (e) {
    showError(e);
  } finally {
    input.value = "";
  }
}
</script>
<template>
  <div class="page-head">
    <h1>{{ title }}</h1>
    <div class="head-actions">
      <button
        v-if="page === 'results' && has('analyst')"
        class="secondary"
        @click="bulk"
      >
        批量录入
      </button>
      <button
        v-if="canCreate"
        class="primary"
        @click="prompt('new:' + cfg.kind, newLabel)"
      >
        <Plus :size="16" />{{ newLabel }}
      </button>
    </div>
  </div>
  <p v-if="error && !item" class="error banner" role="alert">{{ error }}</p>
  <p v-if="notice" class="muted banner" role="status">{{ notice }}</p>
  <section class="panel">
    <form
      class="filters"
      @submit.prevent="
        offset = 1;
        load();
      "
    >
      <label class="search"
        ><Search :size="17" /><input
          v-model="search"
          aria-label="搜索或扫码"
          placeholder="搜索名称、编号或扫码"
      /></label>
      <select
        v-model="state"
        aria-label="按状态筛选"
        @change="
          offset = 1;
          load();
        "
      >
        <option value="">全部状态</option>
        <option v-for="(label, key) in stateLabel" :key="key" :value="key">
          {{ label }}
        </option></select
      ><button class="secondary">查询</button>
    </form>
    <div v-if="!rows.length" class="empty">
      <Search :size="24" />
      <h3>{{ busy ? "正在读取记录" : "暂无符合条件的记录" }}</h3>
    </div>
    <div v-else class="table-scroll">
      <table class="table">
        <thead>
          <tr>
            <th>名称 / 编号</th>
            <th>状态</th>
            <th>关联记录</th>
            <th>版本</th>
            <th>更新时间</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in rows"
            :key="r.id"
            tabindex="0"
            @click="inspect(r.id)"
            @keydown.enter="inspect(r.id)"
          >
            <td>
              <b>{{ r.title }}</b
              ><small>{{ r.code }}</small>
            </td>
            <td>
              <span :class="['pill', badges(r).tone]">{{
                badges(r).label
              }}</span>
            </td>
            <td>{{ r.parent_code || "—" }}</td>
            <td>v{{ r.version }}</td>
            <td>{{ formatTime(r.updated_at) }}</td>
            <td><ChevronRight :size="15" /></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
  <div v-if="total > 30" class="pagination">
    共 {{ total }} 条
    <button
      class="icon-button"
      aria-label="上一页"
      :disabled="offset === 1"
      @click="
        offset--;
        load();
      "
    >
      <ChevronLeft :size="17" /></button
    >{{ offset
    }}<button
      class="icon-button"
      aria-label="下一页"
      :disabled="offset * 30 >= total"
      @click="
        offset++;
        load();
      "
    >
      <ChevronRight :size="17" />
    </button>
  </div>
  <div v-if="item" class="drawer-wrap" @click.self="item = undefined">
    <aside class="drawer" aria-label="记录详情">
      <header class="drawer-head">
        <button
          class="icon-button"
          aria-label="关闭详情"
          @click="item = undefined"
        >
          <ArrowLeft :size="20" />
        </button>
        <div>
          <h2>{{ item.title }}</h2>
          <small>{{ item.code }} · v{{ item.version }}</small>
        </div>
        <span :class="['pill', badges(item).tone]">{{
          badges(item).label
        }}</span>
      </header>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="tabs">
        <button
          v-for="tab in tabs"
          :key="tab"
          :class="{ on: tab === active }"
          @click="showTab(tab)"
        >
          {{ tab }}
        </button>
      </div>
      <div class="drawer-body">
        <template v-if="active === '记录'">
          <dl class="detail-grid">
            <div v-for="v in displayed" :key="v.label">
              <dt>{{ v.label }}</dt>
              <dd>{{ v.value }}</dd>
            </div>
          </dl>
          <div v-if="item.data.standard" class="callout">
            <b>方法与规格</b>
            <p>
              {{ item.data.standard.method }} ·
              {{ item.data.standard.code }} v{{ item.data.standard.version }}
            </p>
            <p>
              {{ item.data.standard.lower }} – {{ item.data.standard.upper }}
              {{ item.data.standard.unit }}
            </p>
          </div>
          <div v-if="item.data.standards" class="callout">
            <b>必检标准</b>
            <p v-for="s in item.data.standards" :key="s.id">
              {{ s.item }} · {{ s.method }} · v{{ s.version }}
            </p>
          </div>
          <div v-if="item.holds.length" class="callout">
            <b>调查与冻结</b>
            <p v-for="h in item.holds" :key="h.id">
              {{ h.code }} · {{ h.reason }} ·
              {{ h.closed_at ? "已关闭" : "待处置" }}
            </p>
          </div>
          <div v-if="item.entries.length" class="callout">
            <b>原始值与修订值</b>
            <p v-for="(r, i) in item.entries" :key="i">
              {{ formatTime(r.created_at) }} · {{ r.original }} →
              {{ r.calculated }} {{ r.unit }} {{ r.reason }}
            </p>
          </div>
          <div
            v-if="item.data.result_snapshot || item.data.results"
            class="callout"
          >
            <b>结果快照</b>
            <p
              v-for="r in item.data.result_snapshot || item.data.results"
              :key="r.id"
            >
              <button class="text-button" @click="inspect(r.id)">
                {{ r.item }}
              </button>
              · {{ r.value }} {{ r.unit }} · {{ r.sample }}
            </p>
          </div>
          <div
            v-if="
              item.parent ||
              item.data.sampling_ids ||
              item.data.batch_id ||
              item.data.sample_id
            "
            class="callout"
          >
            <b>关联记录</b
            ><button
              v-if="item.parent"
              class="secondary"
              @click="inspect(item.parent as string)"
            >
              {{ item.parent_code || "上级记录" }}
            </button>
            <button
              v-for="(id, i) in item.data.sampling_ids"
              :key="id"
              class="secondary"
              @click="inspect(id)"
            >
              采样任务 {{ Number(i) + 1 }}
            </button>
            <button
              v-for="[key, label] in [
                ['sampling_id', '采样任务'],
                ['batch_id', '批次'],
                ['sample_id', '样品'],
              ].filter(([k]) => item?.data[k])"
              :key="key"
              class="secondary"
              @click="inspect(item.data[key])"
            >
              {{ label }}
            </button>
          </div>
          <a
            v-if="item.kind === 'sample'"
            class="secondary"
            :href="
              fileUrl(
                '/record/' +
                  item.id +
                  '/label/?copies=' +
                  (item.data.label_copies || 1),
              )
            "
            target="_blank"
            rel="noopener"
            >打开条码标签</a
          >
        </template>
        <template v-else-if="active === '版本'">
          <details
            v-for="(v, i) in item.revisions"
            :key="v.version"
            class="version"
          >
            <summary>v{{ v.version }} · {{ formatTime(v.created_at) }}</summary>
            <dl>
              <template v-for="(value, key) in v.content.data" :key="key"
                ><dt>{{ labels[String(key)] || key }}</dt>
                <dd>
                  {{ JSON.stringify(value)
                  }}<small
                    v-if="
                      item.revisions[Number(i) + 1] &&
                      JSON.stringify(value) !==
                        JSON.stringify(
                          item.revisions[Number(i) + 1].content.data[key],
                        )
                    "
                    >上一版
                    {{
                      JSON.stringify(
                        item.revisions[Number(i) + 1].content.data[key],
                      ) || "—"
                    }}</small
                  >
                </dd></template
              >
            </dl>
          </details>
        </template>
        <template v-else-if="active === '原始文件'">
          <p v-if="!item.files.length" class="muted">
            {{
              item.jobs.some((j: Data) => j.status === "pending")
                ? "报告正在生成，刷新后查看。"
                : "暂无文件。"
            }}
          </p>
          <a
            v-for="f in item.files"
            :key="f.id"
            class="file-entry"
            :href="fileUrl('/files/' + f.id + '/')"
            ><ArrowDownToLine :size="16" /> {{ f.name }}
            <small>v{{ f.version }}</small></a
          >
          <label
            v-if="
              item.kind === 'test' &&
              item.state === 'running' &&
              item.assigned_to === userId
            "
            class="file-entry"
            >关联原始记录<input type="file" @change="attach"
          /></label>
          <button
            v-if="item.jobs.length"
            class="secondary"
            @click="inspect(item.id, '原始文件')"
          >
            刷新文件
          </button>
        </template>
        <template v-else-if="active === '签名'">
          <div v-for="(sig, i) in item.signatures" :key="i" class="callout">
            <b>{{ sig.signer_name }} · {{ sig.meaning }}</b>
            <p>
              {{ formatTime(sig.signed_at) }} · v{{ sig.revision__version }} ·
              第 {{ sig.position }} 位
            </p>
          </div>
          <p v-if="!item.signatures.length" class="muted">暂无签名记录。</p>
        </template>
        <template v-else>
          <div v-for="(log, i) in audit" :key="i" class="callout">
            <b>{{ log.button_zh }} · {{ log.actor_name }}</b>
            <p>{{ log.occurred_at }} · 版本 {{ log.object_version }}</p>
            <p>{{ log.reason }}</p>
          </div>
          <p v-if="!audit.length" class="muted">暂无记录。</p>
        </template>
      </div>
      <footer class="drawer-actions">
        <button
          v-for="a in item.actions"
          :key="a.key"
          :class="a.signed ? 'primary' : 'secondary'"
          @click="prompt(a.key, a.label, a.signed, a.reason)"
        >
          {{ a.label }}
        </button>
      </footer>
    </aside>
  </div>
  <ActionForm
    v-if="modal"
    :title="modal.label"
    :fields="modal.fields"
    :submit="modal.save"
    @close="modal = undefined"
    @success="modal = undefined"
  />
</template>
