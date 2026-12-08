<script setup lang="ts">
import { ref } from "vue";
import { X } from "lucide-vue-next";
import type { Field } from "./forms";
import type { Data } from "./api";
const props = defineProps<{
  title: string;
  fields: Field[];
  submit: (data: Data, key: string) => Promise<void>;
}>();
const emit = defineEmits<{ close: []; success: [] }>();
const values = ref<Data>(
  Object.fromEntries(
    props.fields.map((f) => [
      f.key,
      f.value ??
        (f.type === "checkbox" ? false : f.type === "multiple" ? [] : ""),
    ]),
  ),
);
const saving = ref(false);
const error = ref("");
let key = crypto.randomUUID();
function hidden(f: Field) {
  return Boolean(
    values.value.category &&
    values.value.category !== "qualification" &&
    ["user_id", "method"].includes(f.key),
  );
}
async function save() {
  saving.value = true;
  error.value = "";
  try {
    const data: Data = {};
    for (const f of props.fields) {
      if (hidden(f)) continue;
      const v = values.value[f.key];
      data[f.key] =
        f.type === "datetime-local"
          ? v
            ? new Date(v).toISOString()
            : ""
          : f.type === "number"
            ? v === ""
              ? null
              : Number(v)
            : f.key === "passed"
              ? v === "true"
              : v;
    }
    await props.submit(data, key);
    emit("success");
  } catch (e) {
    error.value = (e as Error).message;
    values.value.password = "";
    key = crypto.randomUUID();
  } finally {
    saving.value = false;
  }
}
</script>
<template>
  <div
    class="modal-wrap"
    @click.self="!saving && emit('close')"
    @keydown.esc="!saving && emit('close')"
  >
    <form
      class="modal"
      role="dialog"
      aria-modal="true"
      :aria-label="title"
      @submit.prevent="save"
    >
      <header class="panel-head">
        <h2>{{ title }}</h2>
        <button
          class="icon-button"
          type="button"
          aria-label="关闭弹窗"
          :disabled="saving"
          @click="emit('close')"
        >
          <X :size="20" />
        </button>
      </header>
      <div class="modal-body">
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="!fields.length">确认执行“{{ title }}”。</p>
        <template v-for="field in fields" :key="field.key">
          <label
            v-if="!hidden(field)"
            :class="{ check: field.type === 'checkbox' }"
            ><span>{{ field.label }}</span>
            <input
              v-if="field.type === 'checkbox'"
              type="checkbox"
              v-model="values[field.key]"
            />
            <input
              v-else-if="field.type === 'file'"
              type="file"
              :required="field.required"
              @change="
                values[field.key] = (
                  $event.target as HTMLInputElement
                ).files?.[0]
              "
            />
            <textarea
              v-else-if="field.type === 'textarea'"
              v-model="values[field.key]"
              rows="3"
              :required="field.required"
            ></textarea>
            <select
              v-else-if="field.type === 'multiple'"
              v-model="values[field.key]"
              multiple
              :required="field.required"
            >
              <option
                v-for="o in field.options"
                :key="o.value"
                :value="o.value"
              >
                {{ o.label }}
              </option>
            </select>
            <select
              v-else-if="field.type === 'select'"
              v-model="values[field.key]"
              :required="field.required"
            >
              <option value="" disabled>请选择</option>
              <option
                v-for="o in field.options"
                :key="o.value"
                :value="o.value"
              >
                {{ o.label }}
              </option>
            </select>
            <input
              v-else
              v-model="values[field.key]"
              :type="field.type === 'decimal' ? 'text' : field.type || 'text'"
              :required="field.required"
              :autocomplete="
                field.type === 'password' ? 'current-password' : undefined
              "
            />
          </label>
        </template>
      </div>
      <footer class="modal-actions">
        <button
          type="button"
          class="secondary"
          :disabled="saving"
          @click="emit('close')"
        >
          取消</button
        ><button class="primary" :disabled="saving">确认</button>
      </footer>
    </form>
  </div>
</template>
