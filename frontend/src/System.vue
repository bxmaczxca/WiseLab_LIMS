<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  ArrowDownToLine,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Plus,
  Search,
  Send,
} from "lucide-vue-next";
import ActionForm from "./ActionForm.vue";
import {
  api,
  badges,
  formatTime,
  roles as roleLabels,
  type Data,
  type Page,
} from "./api";
import type { Field } from "./forms";
const props = defineProps<{
  base: string;
  page: string;
  title: string;
  roles: string[];
}>();
const has = (...list: string[]) => list.some((r) => props.roles.includes(r));
const rows = ref<Data[]>([]);
const grants = ref<Data[]>([]);
const userInfo = ref<Data>({});
const total = ref(0);
const offset = ref(1);
const error = ref("");
const busy = ref(false);
const question = ref("");
const answer = ref<Data>();
const citation = ref<Data>();
const filter = ref({
  object_key: "",
  actor_name: "",
  button_en: "",
  signed: "",
  from: "",
  to: "",
});
const modal = ref<{
  label: string;
  fields: Field[];
  save: (body: Data, key: string) => Promise<void>;
}>();
const auditNames: Data = {
  object_class: "对象类描述",
  method: "方法描述",
  object_key: "关键字1",
  actor_name: "操作用户姓名",
  operation_type: "操作类型",
  station_code: "工作站编码",
  station_name: "工作站名称",
  occurred_at: "操作时刻",
  timezone_name: "时区",
  signed: "签名标记",
  page_en: "画面英文名",
  page_zh: "画面中文名",
  button_en: "按钮英文名",
  button_zh: "按钮描述",
  object_id: "对象 ID",
  object_version: "对象版本",
  before: "旧值",
  after: "新值",
  reason: "原因",
  request_id: "请求关联号",
};
const apiPath = (path: string) => props.base + path;
const files = (path: string) => "/api/v1" + apiPath(path);
const auditQuery = computed(() => {
  const query = new URLSearchParams({ page: String(offset.value) });
  for (const [key, value] of Object.entries(filter.value)) {
    if (value)
      query.set(
        key,
        ["from", "to"].includes(key) ? new Date(value).toISOString() : value,
      );
  }
  return query.toString();
});
function fail(e: unknown) {
  error.value = (e as Error).message;
}
async function load() {
  busy.value = true;
  error.value = "";
  try {
    if (props.page === "users") {
      userInfo.value = has("admin")
        ? await api<Data>(apiPath("/users/"))
        : { items: [] };
      rows.value = userInfo.value.items;
      grants.value = await api<Data[]>(apiPath("/delegations/"));
    } else if (props.page === "rules") {
      rows.value = await api<Data[]>(apiPath("/signature-rules/"));
    } else if (["operations", "audit", "library"].includes(props.page)) {
      const path =
        props.page === "audit"
          ? "/audit/?" + auditQuery.value
          : props.page === "library"
            ? "/knowledge/?page=" + offset.value
            : "/operations/?page=" + offset.value;
      const result = await api<Page<Data>>(apiPath(path));
      rows.value = result.items;
      total.value = result.total;
    }
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
onMounted(load);
async function ask() {
  busy.value = true;
  error.value = "";
  citation.value = undefined;
  try {
    answer.value = await api(apiPath("/knowledge/ask/"), {
      question: question.value,
    });
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function openCitation(id: number) {
  try {
    citation.value = await api(apiPath("/knowledge/citations/" + id + "/"));
  } catch (e) {
    fail(e);
  }
}
async function action(path: string, data: Data) {
  try {
    await api(apiPath(path), data);
    await load();
  } catch (e) {
    fail(e);
  }
}
function edit(
  label: string,
  fields: Field[],
  save: (data: Data, key: string) => Promise<unknown>,
) {
  modal.value = {
    label,
    fields,
    save: async (data, key) => {
      await save(data, key);
      await load();
    },
  };
}
function upload() {
  edit(
    "上传知识文档",
    [
      { key: "title", label: "文档名称", required: true },
      {
        key: "category",
        label: "资料类别",
        type: "select",
        required: true,
        value: "sop",
        options: [
          { value: "sop", label: "SOP" },
          { value: "guide", label: "操作指南" },
          { value: "policy", label: "制度文件" },
        ],
      },
      {
        key: "roles",
        label: "读取岗位（留空表示本实验室成员）",
        type: "multiple",
        options: Object.entries(roleLabels)
          .filter(([k]) => k !== "demo")
          .map(([value, label]) => ({ value, label })),
      },
      { key: "file", label: "PDF、DOCX 或 TXT", type: "file", required: true },
    ],
    (data, key) => {
      const form = new FormData();
      form.append("file", data.file);
      form.append("category", data.category);
      form.append("title", data.title);
      for (const role of data.roles) form.append("roles", role);
      return api(apiPath("/knowledge/"), form, undefined, key);
    },
  );
}
function editRule(row: Data) {
  edit(
    row.label,
    [
      { key: "meaning", label: "签名含义", value: row.meaning, required: true },
      {
        key: "count",
        label: "顺序签署人数（1–4）",
        type: "number",
        value: row.roles.length,
        required: true,
      },
      {
        key: "remark_required",
        label: "备注必填",
        type: "checkbox",
        value: row.remark_required,
      },
      {
        key: "enabled",
        label: "启用规则",
        type: "checkbox",
        value: row.enabled,
      },
    ],
    (data, key) => {
      if (data.count < 1 || data.count > 4 || !Number.isInteger(data.count))
        throw new Error("签署人数须为 1–4 人。");
      return api(
        apiPath("/signature-rules/"),
        {
          action: row.action,
          version: row.version,
          meaning: data.meaning,
          roles: Array.from({ length: data.count }, () => row.roles[0]),
          remark_required: data.remark_required,
          enabled: data.enabled,
        },
        undefined,
        key,
      );
    },
  );
}
function localDate(value: string) {
  if (!value) return "";
  const date = new Date(value);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}
function userForm(row?: Data) {
  const fields: Field[] = [
    {
      key: "username",
      label: "登录账号",
      value: row?.username,
      required: true,
    },
    { key: "name", label: "姓名", value: row?.name, required: true },
    {
      key: "role",
      label: "岗位",
      type: "select",
      value: row?.role,
      required: true,
      options: Object.entries(userInfo.value.roles ?? {}).map(
        ([value, label]) => ({ value, label: String(label) }),
      ),
    },
    {
      key: "station",
      label: "工作站",
      type: "select",
      value: row?.station,
      required: true,
      options: (userInfo.value.stations ?? []).map((s: Data) => ({
        value: s.code,
        label: s.name,
      })),
    },
    {
      key: "valid_until",
      label: "有效期至",
      type: "datetime-local",
      value: localDate(row?.valid_until),
    },
    {
      key: "enabled",
      label: "启用授权",
      type: "checkbox",
      value: row?.enabled ?? true,
    },
  ];
  if (!row)
    fields.push({
      key: "password",
      label: "初始密码（至少 12 字符）",
      type: "password",
      required: true,
    });
  edit(row ? "更新授权" : "新增授权", fields, (data, key) =>
    api(
      apiPath("/users/"),
      row
        ? {
            ...data,
            username: row.username,
            role: row.role,
            expected: row.expected,
          }
        : data,
      undefined,
      key,
    ),
  );
}
function delegate() {
  edit(
    "批准代理授权",
    [
      { key: "principal", label: "委托人账号", required: true },
      { key: "delegate", label: "代理人账号", required: true },
      {
        key: "role",
        label: "代理岗位",
        type: "select",
        required: true,
        options: [
          { value: "reviewer", label: "技术复核" },
          { value: "approver", label: "质量批准" },
        ],
      },
      {
        key: "starts",
        label: "生效时间",
        type: "datetime-local",
        required: true,
      },
      {
        key: "ends",
        label: "到期时间",
        type: "datetime-local",
        required: true,
      },
    ],
    (data, key) => api(apiPath("/delegations/"), data, undefined, key),
  );
}
</script>
<template>
  <div class="page-head">
    <h1>{{ title }}</h1>
    <button
      v-if="page === 'library' && has('admin', 'it')"
      class="primary"
      @click="upload"
    >
      <Plus :size="16" />上传文档
    </button>
    <button
      v-if="page === 'users' && has('admin')"
      class="primary"
      @click="userForm()"
    >
      <Plus :size="16" />新增授权
    </button>
  </div>
  <p v-if="error" class="error banner" role="alert">{{ error }}</p>
  <section v-if="page === 'ask'" class="panel knowledge-panel">
    <div class="knowledge-intro">
      <div class="metric-icon sage"><BookOpen :size="21" /></div>
      <p class="muted">从已发布的 SOP、操作指南和制度中查找答案。</p>
    </div>
    <form class="ask-form" @submit.prevent="ask">
      <label class="search"
        ><Search :size="17" /><input
          v-model="question"
          aria-label="知识库问题"
          placeholder="输入问题或关键词"
          maxlength="1000"
          required /></label
      ><button class="primary" :disabled="busy"><Send :size="16" />查询</button>
    </form>
    <div v-if="answer" class="answer">
      <p>{{ answer.answer }}</p>
      <button
        v-for="(c, i) in answer.citations"
        :key="c.id"
        class="citation"
        @click="openCitation(c.id)"
      >
        <strong>{{ Number(i) + 1 }}. {{ c.title }}</strong
        ><span>v{{ c.version }} · {{ c.locator }}</span>
        <p>{{ c.excerpt }}</p>
      </button>
    </div>
    <div v-if="citation" class="answer">
      <h3>{{ citation.title }} · {{ citation.locator }}</h3>
      <p>{{ citation.text }}</p>
      <a
        class="secondary"
        :href="files('/knowledge/files/' + citation.source_id + '/')"
        >下载授权原文</a
      >
    </div>
  </section>
  <section v-else-if="page === 'library'" class="panel table-scroll">
    <table v-if="rows.length" class="table">
      <thead>
        <tr>
          <th>文档</th>
          <th>版本</th>
          <th>状态</th>
          <th>向量索引</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id">
          <td>
            <b>{{ r.title }}</b
            ><small>{{ r.name }}</small>
          </td>
          <td>v{{ r.version }}</td>
          <td>{{ badges(r).label }}</td>
          <td>{{ r.indexed ? "已建立" : "待索引" }}</td>
          <td>
            <button
              v-if="has('approver') && r.state === 'draft'"
              class="secondary"
              @click="
                action('/knowledge/versions/' + r.id + '/publish/', {
                  version: r.version,
                })
              "
            >
              发布
            </button>
            <button
              v-if="has('approver') && r.state === 'published'"
              class="secondary"
              @click="
                action('/knowledge/versions/' + r.id + '/withdraw/', {
                  version: r.version,
                })
              "
            >
              撤回
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-else class="empty">暂无文档</div>
  </section>
  <section v-else-if="page === 'audit'" class="panel">
    <form
      class="filters wrap"
      @submit.prevent="
        offset = 1;
        load();
      "
    >
      <input
        v-model="filter.object_key"
        aria-label="记录编号"
        placeholder="记录编号"
      /><input
        v-model="filter.actor_name"
        aria-label="操作人"
        placeholder="操作人"
      />
      <input
        v-model="filter.button_en"
        aria-label="动作编码"
        placeholder="动作编码"
      /><select v-model="filter.signed" aria-label="签名状态">
        <option value="">全部签名状态</option>
        <option value="1">已签名</option>
        <option value="0">无签名</option>
      </select>
      <input
        v-model="filter.from"
        aria-label="开始时间"
        type="datetime-local"
      /><input
        v-model="filter.to"
        aria-label="结束时间"
        type="datetime-local"
      />
      <button class="primary">查询</button
      ><a class="secondary" :href="files('/audit/?format_csv=1&' + auditQuery)"
        ><ArrowDownToLine :size="15" />导出</a
      >
    </form>
    <div class="table-scroll">
      <table v-if="rows.length" class="table">
        <thead>
          <tr>
            <th>时间</th>
            <th>操作人</th>
            <th>记录</th>
            <th>动作</th>
            <th>签名</th>
            <th>详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(a, i) in rows" :key="i">
            <td>{{ a.occurred_at }}</td>
            <td>{{ a.actor_name }}</td>
            <td>{{ a.object_key }}</td>
            <td>{{ a.button_zh }}</td>
            <td>{{ a.signed ? "已签署" : "—" }}</td>
            <td>
              <details>
                <summary>查看</summary>
                <dl>
                  <template v-for="(val, key) in a" :key="key"
                    ><dt>{{ auditNames[key] || key }}</dt>
                    <dd>
                      {{ typeof val === "object" ? JSON.stringify(val) : val }}
                    </dd></template
                  >
                </dl>
              </details>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!rows.length" class="empty">暂无审计记录</div>
  </section>
  <section v-else-if="page === 'rules'" class="panel table-scroll">
    <table class="table">
      <thead>
        <tr>
          <th>动作</th>
          <th>签名含义</th>
          <th>签署人数与岗位</th>
          <th>版本</th>
          <th>状态</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.action">
          <td>
            <b>{{ r.label }}</b
            ><small>{{ r.action }}</small>
          </td>
          <td>{{ r.meaning }}</td>
          <td>{{ r.roles.length }} 人 · {{ roleLabels[r.roles[0]] }}</td>
          <td>v{{ r.version }}</td>
          <td>{{ r.enabled ? "启用" : "停用" }}</td>
          <td><button class="secondary" @click="editRule(r)">配置</button></td>
        </tr>
      </tbody>
    </table>
  </section>
  <template v-else-if="page === 'users'">
    <section v-if="has('admin')" class="panel table-scroll">
      <div class="panel-head"><h2>实验室授权</h2></div>
      <table class="table">
        <thead>
          <tr>
            <th>账号</th>
            <th>姓名</th>
            <th>岗位</th>
            <th>工作站</th>
            <th>状态</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in rows" :key="u.membership_id">
            <td>{{ u.username }}</td>
            <td>{{ u.name }}</td>
            <td>{{ roleLabels[u.role] }}</td>
            <td>{{ u.station }}</td>
            <td>{{ u.enabled ? "已启用" : "已停用" }}</td>
            <td>
              <button
                v-if="u.role !== 'demo'"
                class="secondary"
                @click="userForm(u)"
              >
                管理
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
    <section class="panel stack">
      <div class="panel-head">
        <h2>代理授权</h2>
        <button v-if="has('approver')" class="secondary" @click="delegate">
          新增代理
        </button>
      </div>
      <table v-if="grants.length" class="table">
        <thead>
          <tr>
            <th>委托人</th>
            <th>代理人</th>
            <th>岗位</th>
            <th>到期</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="g in grants" :key="g.id">
            <td>{{ g.principal__username }}</td>
            <td>{{ g.delegate__username }}</td>
            <td>{{ roleLabels[g.role] }}</td>
            <td>{{ formatTime(g.ends) }}</td>
            <td>
              <button
                v-if="has('approver') && !g.revoked"
                class="secondary"
                @click="action('/delegations/', { revoke: g.id })"
              >
                撤销</button
              ><span v-else-if="g.revoked">已撤销</span>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else class="empty">暂无代理授权</div>
    </section>
  </template>
  <section v-else-if="page === 'operations'" class="panel">
    <div class="panel-head">
      <h2>后台任务</h2>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <table v-if="rows.length" class="table">
      <thead>
        <tr>
          <th>记录</th>
          <th>类型</th>
          <th>状态</th>
          <th>尝试次数</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="j in rows" :key="j.id">
          <td>{{ j.code }}</td>
          <td>{{ j.kind === "report" ? "生成 COA" : j.kind }}</td>
          <td>{{ badges(j).label }}</td>
          <td>{{ j.attempts }}</td>
          <td>
            <button
              v-if="j.status === 'failed'"
              class="secondary"
              @click="action('/operations/', { id: j.id })"
            >
              重试
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-else class="empty">暂无后台任务</div>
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
  <ActionForm
    v-if="modal"
    :title="modal.label"
    :fields="modal.fields"
    :submit="modal.save"
    @close="modal = undefined"
    @success="modal = undefined"
  />
</template>
