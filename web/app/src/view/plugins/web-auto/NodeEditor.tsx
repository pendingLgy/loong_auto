import {For, Show, createEffect, createSignal} from "solid-js";
import type {WebAutoNode, WebAutoPolicy, WebAutoTarget} from "./types";
import {DEFAULT_POLICY, WEB_AUTO_ACTIONS, actionDefinition} from "./actions";
import {useLocaleContext} from "../../../context/LocaleContext";

export interface NodeEditorProps {
  node: WebAutoNode;
  onChange: (patch: Partial<WebAutoNode>) => void;
  onRemove: () => void;
}

const inputClass = "h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-[12px] text-slate-700 outline-none transition placeholder:text-slate-400 focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200";
const labelClass = "grid gap-1 text-[11px] text-slate-500 dark:text-slate-400";

export function NodeEditor(props: NodeEditorProps) {
  const {t} = useLocaleContext();
  const [paramsText, setParamsText] = createSignal(JSON.stringify(props.node.params ?? {}, null, 2));
  const [saveAsText, setSaveAsText] = createSignal(JSON.stringify(props.node.save_as ?? {}, null, 2));
  const [paramsError, setParamsError] = createSignal("");
  const [saveAsError, setSaveAsError] = createSignal("");

  createEffect(
    () => ({id: props.node.id, params: props.node.params}),
    ({params}) => {
      setParamsText(JSON.stringify(params ?? {}, null, 2));
      setParamsError("");
    },
  );
  createEffect(
    () => ({id: props.node.id, saveAs: props.node.save_as}),
    ({saveAs}) => {
      setSaveAsText(JSON.stringify(saveAs ?? {}, null, 2));
      setSaveAsError("");
    },
  );

  const updateTarget = (patch: Partial<WebAutoTarget>) => {
    props.onChange({target: {...props.node.target, ...patch}});
  };
  const updatePolicy = (patch: Partial<WebAutoPolicy>) => {
    props.onChange({policy: {...DEFAULT_POLICY, ...props.node.policy, ...patch}});
  };
  const applyParams = () => {
    try {
      const value = JSON.parse(paramsText() || "{}");
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        throw new Error("params must be a JSON object");
      }
      props.onChange({params: value as Record<string, unknown>});
      setParamsError("");
    } catch {
      setParamsError(t("webAuto.params", "参数（JSON）") + " invalid");
    }
  };
  const applySaveAs = () => {
    try {
      const value = JSON.parse(saveAsText() || "{}");
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        throw new Error("save_as must be a JSON object");
      }
      props.onChange({save_as: value as Record<string, string>});
      setSaveAsError("");
    } catch {
      setSaveAsError(t("webAuto.outputMapping", "输出映射（JSON）") + " invalid");
    }
  };
  const action = () => actionDefinition(props.node.action_id);

  return (
    <div class="grid gap-3">
      <div class="flex items-start justify-between gap-2">
        <div class="grid gap-0.5">
          <span class="text-[12px] font-semibold text-slate-700 dark:text-slate-200">{props.node.id}</span>
          <span class="text-[11px] text-slate-400 dark:text-slate-500">{props.node.name}</span>
        </div>
        <button type="button" onClick={props.onRemove} class="shrink-0 rounded-md px-2 py-1 text-[11px] text-red-500 outline-none transition hover:bg-red-50 focus-visible:ring-2 focus-visible:ring-red-500/30 dark:hover:bg-red-500/10">
          {t("webAuto.delete", "删除")}
        </button>
      </div>

      <label class={labelClass}>
        {t("webAuto.name", "名称")}
        <input class={inputClass} value={props.node.name} onInput={(event) => props.onChange({name: event.currentTarget.value})}/>
      </label>

      <label class={labelClass}>
        {t("webAuto.alias", "别名")}
        <input
          class={inputClass}
          placeholder={t("webAuto.alias", "别名")}
          value={props.node.alias ?? ""}
          onInput={(event) => props.onChange({alias: event.currentTarget.value || undefined})}
        />
      </label>

      <div class="grid grid-cols-2 gap-2">
        <label class={labelClass}>
          {t("webAuto.kind", "类型")}
          <select class={inputClass} value={props.node.kind} onChange={(event) => {
            const kind = event.currentTarget.value as WebAutoNode["kind"];
            props.onChange({kind, action_id: kind === "action" ? props.node.action_id ?? "open_page" : undefined});
          }}>
            <option value="action">action</option>
            <option value="branch">branch</option>
            <option value="group">group</option>
          </select>
        </label>

        <label class={labelClass}>
          {t("webAuto.action", "动作")}
          <select class={inputClass} value={props.node.action_id ?? ""} disabled={props.node.kind !== "action"} onChange={(event) => props.onChange({action_id: event.currentTarget.value as WebAutoNode["action_id"]})}>
            <option value="">-</option>
            <For each={WEB_AUTO_ACTIONS}>{(item) => <option value={item.id}>{item.label}</option>}</For>
          </select>
        </label>
      </div>

      <label class="flex items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
        <input type="checkbox" checked={props.node.enabled !== false} onChange={(event) => props.onChange({enabled: event.currentTarget.checked})}/>
        {t("webAuto.enabled", "启用")}
      </label>

      <label class={labelClass}>
        {t("webAuto.params", "参数（JSON）")}
        <textarea rows="4" class="min-h-[80px] w-full rounded-md border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200" value={paramsText()} onInput={(event) => setParamsText(event.currentTarget.value)} onBlur={applyParams}/>
        <Show when={paramsError()}>
          <span role="alert" class="text-red-500">{paramsError()}</span>
        </Show>
      </label>

      <Show when={action()?.requiresTarget}>
        <fieldset class="grid gap-2 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
          <legend class="px-1 text-[11px] text-slate-500 dark:text-slate-400">{t("webAuto.target", "目标定位")}</legend>
          <label class={labelClass}>
            {t("webAuto.targetTestid", "data-testid")}
            <input class={inputClass} value={props.node.target?.testid ?? ""} onInput={(event) => updateTarget({testid: event.currentTarget.value})}/>
          </label>
          <div class="grid grid-cols-2 gap-2">
            <label class={labelClass}>
              {t("webAuto.targetRole", "ARIA 角色")}
              <input class={inputClass} value={props.node.target?.role?.role ?? ""} onInput={(event) => updateTarget({role: {...props.node.target?.role, role: event.currentTarget.value}})}/>
            </label>
            <label class={labelClass}>
              {t("webAuto.targetRoleName", "角色名称")}
              <input class={inputClass} value={props.node.target?.role?.name ?? ""} onInput={(event) => updateTarget({role: {...props.node.target?.role, role: props.node.target?.role?.role ?? "", name: event.currentTarget.value}})}/>
            </label>
          </div>
          <div class="grid grid-cols-2 gap-2">
            <label class={labelClass}>
              {t("webAuto.targetLabel", "标签文本")}
              <input class={inputClass} value={props.node.target?.label ?? ""} onInput={(event) => updateTarget({label: event.currentTarget.value})}/>
            </label>
            <label class={labelClass}>
              {t("webAuto.fieldType", "字段类型")}
              <select class={inputClass} value={props.node.target?.field_type ?? ""} onChange={(event) => updateTarget({field_type: event.currentTarget.value as WebAutoTarget["field_type"] || undefined})}>
                <option value="">-</option>
                <option value="text">text</option>
                <option value="number">number</option>
                <option value="select">select</option>
                <option value="checkbox">checkbox</option>
                <option value="radio">radio</option>
                <option value="date">date</option>
                <option value="button">button</option>
              </select>
            </label>
          </div>
          <label class={labelClass}>
            {t("webAuto.targetCss", "CSS 选择器")}
            <input class={inputClass} value={props.node.target?.css ?? ""} onInput={(event) => updateTarget({css: event.currentTarget.value})}/>
          </label>
        </fieldset>
      </Show>

      <Show when={props.node.dom_scope || action()?.usesDomScope}>
        <fieldset class="grid gap-2 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
          <legend class="px-1 text-[11px] text-slate-500 dark:text-slate-400">{t("webAuto.scope", "DOM 范围")}</legend>
          <label class={labelClass}>
            {t("webAuto.prompt", "范围提示")}
            <textarea rows="2" class={inputClass} value={props.node.dom_scope?.prompt ?? ""} onInput={(event) => props.onChange({dom_scope: {...props.node.dom_scope, prompt: event.currentTarget.value}})}/>
          </label>
          <label class={labelClass}>
            {t("webAuto.maxNodes", "最大节点数")}
            <input type="number" min="1" max="100" class={inputClass} value={props.node.dom_scope?.max_nodes ?? 30} onInput={(event) => props.onChange({dom_scope: {...props.node.dom_scope, max_nodes: Number(event.currentTarget.value)}})}/>
          </label>
        </fieldset>
      </Show>

      <fieldset class="grid gap-2 rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <legend class="px-1 text-[11px] text-slate-500 dark:text-slate-400">{t("webAuto.policy", "执行策略")}</legend>
        <div class="grid grid-cols-2 gap-2">
          <label class={labelClass}>
            {t("webAuto.timeout", "超时（毫秒）")}
            <input type="number" min="1" class={inputClass} value={props.node.policy?.timeout_ms ?? DEFAULT_POLICY.timeout_ms} onInput={(event) => updatePolicy({timeout_ms: Number(event.currentTarget.value)})}/>
          </label>
          <label class={labelClass}>
            {t("webAuto.retries", "最大重试次数")}
            <input type="number" min="0" class={inputClass} value={props.node.policy?.max_retries ?? DEFAULT_POLICY.max_retries} onInput={(event) => updatePolicy({max_retries: Number(event.currentTarget.value)})}/>
          </label>
        </div>
        <label class={labelClass}>
          {t("webAuto.onError", "失败处理")}
          <select class={inputClass} value={props.node.policy?.on_error ?? DEFAULT_POLICY.on_error} onChange={(event) => updatePolicy({on_error: event.currentTarget.value as WebAutoPolicy["on_error"]})}>
            <option value="abort">abort</option>
            <option value="skip">skip</option>
            <option value="review">review</option>
          </select>
        </label>
      </fieldset>

      <label class={labelClass}>
        {t("webAuto.outputMapping", "输出映射（JSON）")}
        <textarea rows="2" class="min-h-[48px] w-full rounded-md border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200" value={saveAsText()} onInput={(event) => setSaveAsText(event.currentTarget.value)} onBlur={applySaveAs}/>
        <Show when={saveAsError()}>
          <span role="alert" class="text-red-500">{saveAsError()}</span>
        </Show>
      </label>
    </div>
  );
}
