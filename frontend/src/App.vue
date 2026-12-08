<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  ArrowUpRight,
  Bell,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  Clock3,
  FileText,
  FlaskConical,
  LogOut,
  Menu,
  PackageCheck,
  ShieldCheck,
  TriangleAlert,
} from "lucide-vue-next";
import {
  api,
  badges,
  formatTime,
  type Data,
  type Page,
  type Session,
} from "./api";
import { navigation, recordPages } from "./navigation";
import Records from "./Records.vue";
import System from "./System.vue";

const session = ref<Session>({ user: null, demo: false });
const labId = ref<number>();
const lab = computed(() =>
  session.value.labs?.find((item) => item.id === labId.value),
);
const roles = computed(() => lab.value?.roles ?? []);
const page = ref("dashboard");
const target = ref("");
const user = ref("");
const password = ref("");
const error = ref("");
const ready = ref(false);
const loading = ref(false);
const mobile = ref(false);
const expanded = ref(["工作台", "样品", "检验", "报告", "知识库"]);
const reports = ref<Data[]>([]);
const queue = ref<{ row: Data; page: string }[]>([]);
const date = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "long",
  timeZone: "Asia/Shanghai",
}).format(new Date());
const cards = [
  {
    label: "待提交委托",
    icon: FileText,
    kind: "order",
    page: "orders",
    query: "state=draft",
    color: "sage",
  },
  {
    label: "待接收样品",
    icon: PackageCheck,
    kind: "sample",
    page: "samples",
    query: "state=registered",
    color: "blue",
  },
  {
    label: "待复核结果",
    icon: ShieldCheck,
    kind: "test",
    page: "review",
    query: "state=submitted&held=0",
    color: "violet",
  },
  {
    label: "待处置异常",
    icon: TriangleAlert,
    kind: "test",
    page: "holds",
    query: "held=1",
    color: "sand",
  },
];
const counts = ref([0, 0, 0, 0]);
const has = (...values: string[]) =>
  values.some((v) => roles.value.includes(v));
function visible(id: string) {
  if (id === "users") return has("admin", "approver");
  if (id === "rules") return has("admin");
  if (id === "audit") return has("admin", "reviewer", "approver", "it");
  if (id === "csv" || id === "operations") return has("admin", "it");
  if (id === "library") return has("admin", "it", "approver");
  if (recordPages[id]?.kind === "test")
    return roles.value.some((r) => !["demo", "requester"].includes(r));
  return true;
}
const sections = computed(() =>
  navigation
    .map((s) => ({
      ...s,
      groups: s.groups
        .map((g) => ({ ...g, pages: g.pages.filter((p) => visible(p[0])) }))
        .filter((g) => g.pages.length),
    }))
    .filter((s) => s.groups.length),
);
const heading = computed(() =>
  sections.value
    .flatMap((s) => s.groups)
    .flatMap((g) =>
      g.pages.map(([id, label]) => ({ id, label, group: g.name })),
    )
    .find((x) => x.id === page.value),
);
const root = computed(() => "/labs/" + labId.value);
let dashboardRequest = 0;
function expand(name: string) {
  expanded.value = expanded.value.includes(name)
    ? expanded.value.filter((v) => v !== name)
    : [...expanded.value, name];
}
async function dashboard() {
  const request = ++dashboardRequest;
  const base = root.value;
  counts.value = [0, 0, 0, 0];
  queue.value = [];
  reports.value = [];
  try {
    const results = await Promise.all([
      ...cards.map((card) =>
        api<Page<Data>>(
          base + "/records/" + card.kind + "/?limit=5&" + card.query,
        ),
      ),
      api<Page<Data>>(base + "/records/report/?limit=5"),
    ]);
    if (request !== dashboardRequest || page.value !== "dashboard") return;
    counts.value = results.slice(0, 4).map((r) => r.total);
    reports.value = results[4].items;
    queue.value = results
      .slice(0, 4)
      .flatMap((r, i) => r.items.map((row) => ({ row, page: cards[i].page })))
      .slice(0, 8);
  } catch (e) {
    if (request === dashboardRequest) error.value = String(e);
  }
}
function go(next: string, id = "") {
  if (!visible(next)) return;
  page.value = next;
  target.value = id;
  mobile.value = false;
  if (next === "dashboard" && labId.value) void dashboard();
}
function localStorageSave() {
  if (labId.value) localStorage.setItem("wiselab-lab", String(labId.value));
  go("dashboard");
}
function selectLab() {
  const previous = Number(localStorage.getItem("wiselab-lab"));
  labId.value =
    session.value.labs?.find((l) => l.id === previous)?.id ??
    session.value.labs?.[0]?.id;
  go("dashboard");
}
async function authenticate() {
  loading.value = true;
  error.value = "";
  try {
    session.value = await api("/session/", {
      username: user.value,
      password: password.value,
    });
    selectLab();
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    password.value = "";
    loading.value = false;
  }
}
async function signOut() {
  try {
    await api("/session/", undefined, "DELETE");
    dashboardRequest++;
    session.value = { user: null, demo: session.value.demo };
    labId.value = undefined;
    user.value = "";
    error.value = "";
  } catch (e) {
    error.value = (e as Error).message;
  }
}
onMounted(async () => {
  try {
    session.value = await api("/session/");
    selectLab();
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    ready.value = true;
  }
});
</script>
<template>
  <div v-if="!ready" class="loading-screen">
    <FlaskConical :size="30" />正在加载工作台
  </div>
  <main v-else-if="!session.user" class="login">
    <section class="login-brand">
      <div class="brand-mark"><FlaskConical :size="24" /></div>
      <div>
        <div class="eyebrow">WiseLab-LIMS</div>
        <h1>制药质量控制<br />实验室工作台</h1>
      </div>
      <p>管理样品、检验结果和质量记录。</p>
    </section>
    <form class="login-card" @submit.prevent="authenticate">
      <h2>登录工作台</h2>
      <p v-if="session.demo" class="muted">演示环境 · 使用独立岗位账号</p>
      <label
        >账号<input
          v-model="user"
          autocomplete="username"
          placeholder="输入账号"
          required
      /></label>
      <label
        >密码<input
          v-model="password"
          type="password"
          autocomplete="current-password"
          placeholder="输入密码"
          required
      /></label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button class="primary" :disabled="loading">登录</button>
    </form>
  </main>
  <div v-else class="shell">
    <button
      v-if="mobile"
      class="mobile-overlay"
      aria-label="关闭菜单"
      @click="mobile = false"
    ></button>
    <aside :class="['sidebar', { opened: mobile }]">
      <div class="brand">
        <div class="brand-mark"><FlaskConical :size="22" /></div>
        <div><strong>WiseLab-LIMS</strong><span>制药质量控制</span></div>
      </div>
      <nav aria-label="主导航">
        <section
          v-for="section in sections"
          :key="section.section"
          class="nav-section"
        >
          <h2>{{ section.section }}</h2>
          <template v-for="group in section.groups" :key="group.name">
            <button
              :class="[
                'nav-group',
                { active: group.pages.some((p) => p[0] === page) },
              ]"
              :aria-expanded="
                group.pages.length > 1
                  ? expanded.includes(group.name)
                  : undefined
              "
              @click="
                group.pages.length === 1
                  ? go(group.pages[0][0])
                  : expand(group.name)
              "
            >
              <component :is="group.icon" :size="17" /><span>{{
                group.name
              }}</span>
              <ChevronDown
                v-if="group.pages.length > 1"
                :size="14"
                :class="{ turned: !expanded.includes(group.name) }"
              />
            </button>
            <div
              v-if="group.pages.length > 1 && expanded.includes(group.name)"
              class="subnav"
            >
              <button
                v-for="[id, label] in group.pages"
                :key="id"
                :class="{ selected: page === id }"
                @click="go(id)"
              >
                {{ label }}
              </button>
            </div>
          </template>
        </section>
      </nav>
      <div class="sidebar-footer">
        <span class="online-dot"></span
        >{{ session.demo ? "演示环境" : "内网环境" }}
      </div>
    </aside>
    <main class="workspace">
      <header class="topbar">
        <button
          class="icon-button mobile-menu"
          aria-label="打开菜单"
          @click="mobile = true"
        >
          <Menu :size="21" />
        </button>
        <div class="breadcrumb">
          <span>{{ heading?.group }}</span
          ><ChevronRight :size="13" /><strong>{{ heading?.label }}</strong>
        </div>
        <div class="toptools">
          <select
            v-if="(session.labs?.length || 0) > 1"
            aria-label="实验室"
            v-model="labId"
            @change="localStorageSave()"
          >
            <option v-for="l in session.labs" :key="l.id" :value="l.id">
              {{ l.name }}
            </option>
          </select>
          <span v-else class="lab-name">{{ lab?.name }}</span>
          <button
            v-if="visible('exceptions')"
            class="icon-button header-alert"
            aria-label="异常待办"
            @click="go('exceptions')"
          >
            <Bell :size="18" />
          </button>
          <div class="profile">
            <div class="avatar">{{ session.user.name[0] }}</div>
            <div>
              <b>{{ session.user.name }}</b
              ><small>{{ lab?.labels.join("、") }}</small>
            </div>
          </div>
          <button class="icon-button" aria-label="退出登录" @click="signOut">
            <LogOut :size="18" />
          </button>
        </div>
      </header>
      <div class="content">
        <p v-if="error" class="banner error" role="alert">{{ error }}</p>
        <template v-if="!labId"
          ><h1>实验室访问</h1>
          <p class="muted">此账号暂无有效实验室授权。</p></template
        >
        <template v-else-if="page === 'dashboard'">
          <div class="page-head">
            <div>
              <h1>我的待办</h1>
              <p class="muted">{{ lab?.name }}的样品、检验与报告进度</p>
            </div>
            <span class="today">{{ date }}</span>
          </div>
          <div class="metric-grid">
            <button
              v-for="(card, i) in cards"
              :key="card.label"
              class="metric"
              :disabled="!visible(card.page)"
              @click="go(card.page)"
            >
              <span :class="['metric-icon', card.color]"
                ><component :is="card.icon" :size="19" /></span
              ><ArrowUpRight class="card-arrow" :size="16" /><strong>{{
                counts[i]
              }}</strong
              ><span>{{ card.label }}</span>
            </button>
          </div>
          <div class="work-grid">
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h2>待办记录</h2>
                  <p class="muted">按当前岗位权限显示</p>
                </div>
                <Clock3 :size="18" />
              </div>
              <table v-if="queue.length" class="table">
                <thead>
                  <tr>
                    <th>记录</th>
                    <th>状态</th>
                    <th>更新时间</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="{ row, page: destination } in queue"
                    :key="row.id"
                    tabindex="0"
                    @click="go(destination, row.id)"
                    @keydown.enter="go(destination, row.id)"
                  >
                    <td>
                      <b>{{ row.title }}</b
                      ><small>{{ row.code }}</small>
                    </td>
                    <td>
                      <span :class="['pill', badges(row).tone]">{{
                        badges(row).label
                      }}</span>
                    </td>
                    <td>{{ formatTime(row.updated_at) }}</td>
                  </tr>
                </tbody>
              </table>
              <div v-else class="empty">
                <CircleCheck :size="26" />
                <h3>暂无待办记录</h3>
                <p>待接收样品、待复核结果和异常会显示在这里。</p>
              </div>
            </section>
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h2>近期报告</h2>
                  <p class="muted">批次检验报告与 COA</p>
                </div>
                <button
                  class="icon-button"
                  aria-label="查看报告"
                  @click="go('reports')"
                >
                  <ArrowUpRight :size="18" />
                </button>
              </div>
              <button
                v-for="row in reports"
                :key="row.id"
                class="report-row"
                @click="go('reports', row.id)"
              >
                <span class="metric-icon sage"><FileText :size="17" /></span
                ><span
                  ><b>{{ row.title }}</b
                  ><small>{{ row.code }}</small></span
                ><span :class="['pill', badges(row).tone]">{{
                  badges(row).label
                }}</span>
              </button>
              <div v-if="!reports.length" class="empty report-empty">
                <FileText :size="24" />
                <h3>暂无报告</h3>
                <p>批准批次检验结论后生成报告草稿。</p>
              </div>
            </section>
          </div>
        </template>
        <Records
          v-else-if="recordPages[page]"
          :key="labId + page + target"
          :base="root"
          :page="page"
          :title="heading?.label || ''"
          :initial="target"
          :roles="roles"
          :user-id="session.user.id"
        />
        <System
          v-else
          :key="labId + page"
          :base="root"
          :page="page"
          :title="heading?.label || ''"
          :roles="roles"
        />
      </div>
    </main>
  </div>
</template>
