import {For, Show, createSignal} from "solid-js";
import type {
  WebAutoClickActionRule,
  WebAutoFieldRule,
  WebAutoFillRule,
  WebAutoLocalStoragePolicy,
  WebAutoNode,
} from "./types";
import {defaultCookiePolicy, defaultLocalStoragePolicy} from "./actions";
import {useLocaleContext} from "../../../context/LocaleContext";

export interface NodeEditorProps {
  node: WebAutoNode;
  onChange: (patch: Partial<WebAutoNode>) => void;
  onRemove: () => void;
}

const inputClass = "h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-[12px] text-slate-700 outline-none transition placeholder:text-slate-400 focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200";
const labelClass = "grid gap-1 text-[11px] text-slate-500 dark:text-slate-400";
const areaClass = "min-h-[72px] w-full rounded-md border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200";
const checkClass = "flex items-center gap-1.5 text-[11px] text-slate-600 dark:text-slate-300";

function linesToText(values: string[] | undefined): string {
  return (values ?? []).join("\n");
}

function textToLines(value: string): string[] {
  return value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

export function NodeEditor(props: NodeEditorProps) {
  const {t} = useLocaleContext();
  const [ruleError, setRuleError] = createSignal("");
  const patch = (value: Partial<WebAutoNode>) => props.onChange(value);
  const updateFailure = (value: Partial<WebAutoNode["on_failure"]>) => patch({on_failure: {...props.node.on_failure, ...value}});
  const updateCookies = (value: Partial<WebAutoNode["cookies"]>) => patch({cookies: {...defaultCookiePolicy(), ...props.node.cookies, ...value}});
  const updateLocal = (value: Partial<WebAutoLocalStoragePolicy>) => patch({local_storage: {...defaultLocalStoragePolicy(), ...props.node.local_storage, ...value}});
  const clickAction = () => props.node.click_action;
  const updateClick = (value: Partial<WebAutoClickActionRule>) => patch({click_action: {...(props.node.click_action ?? {selectors: []}), ...value}});
  const fillRules = () => props.node.fill_rules ?? {};
  const extractRules = () => props.node.extract_rules ?? {};

  const renameFillRule = (oldName: string, rawName: string) => {
    const name = rawName.trim();
    if (!name) {
      setRuleError(t("webAuto.ruleNameEmpty", "规则名称不能为空"));
      return;
    }
    if (name === oldName) {
      setRuleError("");
      return;
    }
    const current = fillRules();
    if (Object.prototype.hasOwnProperty.call(current, name)) {
      setRuleError(t("webAuto.ruleNameExists", "规则名称已存在"));
      return;
    }
    const next: Record<string, WebAutoFillRule> = {};
    for (const [key, value] of Object.entries(current)) {
      next[key === oldName ? name : key] = value;
    }
    setRuleError("");
    patch({fill_rules: next});
  };

  const renameExtractRule = (oldName: string, rawName: string) => {
    const name = rawName.trim();
    if (!name) {
      setRuleError(t("webAuto.ruleNameEmpty", "规则名称不能为空"));
      return;
    }
    if (name === oldName) {
      setRuleError("");
      return;
    }
    const current = extractRules();
    if (Object.prototype.hasOwnProperty.call(current, name)) {
      setRuleError(t("webAuto.ruleNameExists", "规则名称已存在"));
      return;
    }
    const next: Record<string, WebAutoFieldRule> = {};
    for (const [key, value] of Object.entries(current)) {
      next[key === oldName ? name : key] = value;
    }
    setRuleError("");
    patch({extract_rules: next});
  };

  return (
    <div class="grid gap-3">
      <div class="flex items-start justify-between gap-2">
        <div class="grid gap-0.5">
          <span class="text-[12px] font-semibold text-slate-700 dark:text-slate-200">{props.node.node_id}</span>
          <span class="text-[11px] text-slate-400 dark:text-slate-500">{props.node.node_name}</span>
        </div>
        <button type="button" onClick={props.onRemove} class="shrink-0 rounded-md px-2 py-1 text-[11px] text-red-500 outline-none transition hover:bg-red-50 focus-visible:ring-2 focus-visible:ring-red-500/30 dark:hover:bg-red-500/10">
          {t("webAuto.delete", "删除")}
        </button>
      </div>

      <div class="grid grid-cols-2 gap-2">
        <label class={labelClass}>
          {t("webAuto.nodeId", "节点 ID")}
          <input class={inputClass} value={props.node.node_id} readonly aria-readonly="true"/>
        </label>
        <label class={labelClass}>
          {t("webAuto.nodeName", "节点名称")}
          <input class={inputClass} value={props.node.node_name} onInput={(event) => patch({node_name: event.currentTarget.value})}/>
        </label>
      </div>

      <label class={labelClass}>
        {t("webAuto.url", "节点 URL")}
        <input class={inputClass} placeholder="https://example.com/path/{var}" value={props.node.url ?? ""} onInput={(event) => patch({url: event.currentTarget.value || null})}/>
      </label>

      <div class="flex flex-wrap gap-3">
        <label class={checkClass}>
          <input type="checkbox" checked={props.node.reload} onChange={(event) => patch({reload: event.currentTarget.checked})}/>
          {t("webAuto.reload", "执行前重新加载页面")}
        </label>
        <label class={checkClass}>
          <input type="checkbox" checked={props.node.continue_on_success} onChange={(event) => patch({continue_on_success: event.currentTarget.checked})}/>
          {t("webAuto.continueOnSuccess", "成功后继续下一个节点")}
        </label>
      </div>

      <label class={labelClass}>
        {t("webAuto.extractPrompt", "提取提示词（交给 Agent）")}
        <textarea rows="2" class={areaClass} value={props.node.extract_prompt ?? ""} onInput={(event) => patch({extract_prompt: event.currentTarget.value || null})}/>
      </label>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.onFailure", "失败处理策略")}
        </summary>
        <div class="mt-2 grid gap-2">
        <div class="grid grid-cols-2 gap-2">
          <label class={labelClass}>
            {t("webAuto.strategy", "策略")}
            <select class={inputClass} value={props.node.on_failure.strategy} onChange={(event) => updateFailure({strategy: event.currentTarget.value as WebAutoNode["on_failure"]["strategy"]})}>
              <option value="return_direct">return_direct</option>
              <option value="retry">retry</option>
            </select>
          </label>
          <label class={labelClass}>
            {t("webAuto.retryCount", "重试次数")}
            <input type="number" min="0" class={inputClass} value={props.node.on_failure.retry_count} onInput={(event) => updateFailure({retry_count: Math.max(0, Number(event.currentTarget.value) || 0)})}/>
          </label>
        </div>
        </div>
      </details>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.fillRules", "填充规则")}
        </summary>
        <div class="mt-2 grid gap-2">
        <For each={Object.entries(fillRules())}>{(entry) => {
          const [name, rule] = entry as [string, WebAutoFillRule];
          return (
            <div class="grid gap-1.5 rounded-md border border-slate-200 p-2 dark:border-slate-700">
              <div class="flex items-center justify-between gap-2">
                <label class="flex min-w-0 flex-1 items-center gap-1 text-[10px] text-slate-500 dark:text-slate-400">
                  {t("webAuto.ruleName", "规则名称")}
                  <input
                    class="h-7 min-w-0 flex-1 rounded-md border border-slate-200 bg-white px-1.5 text-[11px] text-slate-600 outline-none focus:border-indigo-400 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300"
                    value={name}
                    onBlur={(event) => renameFillRule(name, event.currentTarget.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") event.currentTarget.blur();
                    }}
                  />
                </label>
                <button type="button" aria-label={t("webAuto.delete", "删除")} class="text-[11px] text-red-500" onClick={() => {
                  const next = {...fillRules()};
                  delete next[name];
                  patch({fill_rules: next});
                }}>×</button>
              </div>
              <label class={labelClass}>{t("webAuto.selectors", "选择器（每行一个）")}
                <textarea rows="2" class={areaClass} value={linesToText(rule.selectors)} onInput={(event) => patch({fill_rules: {...fillRules(), [name]: {...rule, selectors: textToLines(event.currentTarget.value)}}})}/>
              </label>
              <label class={labelClass}>{t("webAuto.value", "填充值")}
                <input class={inputClass} value={rule.value} onInput={(event) => patch({fill_rules: {...fillRules(), [name]: {...rule, value: event.currentTarget.value}}})}/>
              </label>
              <div class="flex flex-wrap gap-3">
                <label class={checkClass}><input type="checkbox" checked={rule.clear_first} onChange={(event) => patch({fill_rules: {...fillRules(), [name]: {...rule, clear_first: event.currentTarget.checked}}})}/>{t("webAuto.clearFirst", "先清空")}</label>
                <label class={checkClass}><input type="checkbox" checked={rule.required} onChange={(event) => patch({fill_rules: {...fillRules(), [name]: {...rule, required: event.currentTarget.checked}}})}/>{t("webAuto.required", "必填")}</label>
                <label class={checkClass}><input type="checkbox" checked={rule.secret} onChange={(event) => patch({fill_rules: {...fillRules(), [name]: {...rule, secret: event.currentTarget.checked}}})}/>{t("webAuto.secret", "密钥")}</label>
              </div>
            </div>
          );
        }}</For>
        <Show when={ruleError()}><span role="alert" class="text-[11px] text-red-500">{ruleError()}</span></Show>
        <button type="button" class="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 dark:border-slate-700 dark:text-slate-300" onClick={() => {
          let index = Object.keys(fillRules()).length + 1;
          while (fillRules()[`field_${index}`]) index += 1;
          patch({fill_rules: {...fillRules(), [`field_${index}`]: {selectors: [], value: "", clear_first: true, required: true, secret: false}}});
        }}>+ {t("webAuto.addFillRule", "添加填充规则")}</button>
        </div>
      </details>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.extractRules", "提取规则")}
        </summary>
        <div class="mt-2 grid gap-2">
        <For each={Object.entries(extractRules())}>{(entry) => {
          const [name, rule] = entry as [string, WebAutoFieldRule];
          return (
            <div class="grid gap-1.5 rounded-md border border-slate-200 p-2 dark:border-slate-700">
              <div class="flex items-center justify-between gap-2">
                <label class="flex min-w-0 flex-1 items-center gap-1 text-[10px] text-slate-500 dark:text-slate-400">
                  {t("webAuto.ruleName", "规则名称")}
                  <input
                    class="h-7 min-w-0 flex-1 rounded-md border border-slate-200 bg-white px-1.5 text-[11px] text-slate-600 outline-none focus:border-indigo-400 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300"
                    value={name}
                    onBlur={(event) => renameExtractRule(name, event.currentTarget.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") event.currentTarget.blur();
                    }}
                  />
                </label>
                <button type="button" aria-label={t("webAuto.delete", "删除")} class="text-[11px] text-red-500" onClick={() => {
                  const next = {...extractRules()};
                  delete next[name];
                  patch({extract_rules: next});
                }}>×</button>
              </div>
              <label class={labelClass}>{t("webAuto.selectors", "选择器（每行一个）")}
                <textarea rows="2" class={areaClass} value={linesToText(rule.selectors)} onInput={(event) => patch({extract_rules: {...extractRules(), [name]: {...rule, selectors: textToLines(event.currentTarget.value)}}})}/>
              </label>
              <div class="grid grid-cols-2 gap-2">
                <label class={labelClass}>{t("webAuto.attribute", "属性")}
                  <select class={inputClass} value={rule.attr ?? "text"} onChange={(event) => patch({extract_rules: {...extractRules(), [name]: {...rule, attr: event.currentTarget.value as WebAutoFieldRule["attr"]}}})}>
                    <option value="text">text</option>
                    <option value="html">html</option>
                    <option value="value">value</option>
                    <option value="other">other</option>
                  </select>
                </label>
                <label class={labelClass}>{t("webAuto.transform", "转换")}
                  <select class={inputClass} value={rule.transform ?? ""} onChange={(event) => patch({extract_rules: {...extractRules(), [name]: {...rule, transform: (event.currentTarget.value || null) as WebAutoFieldRule["transform"]}}})}>
                    <option value="">{t("webAuto.noTransform", "不转换")}</option>
                    <option value="trim">trim</option>
                    <option value="lower">lower</option>
                    <option value="upper">upper</option>
                  </select>
                </label>
              </div>
              <label class={checkClass}><input type="checkbox" checked={rule.required} onChange={(event) => patch({extract_rules: {...extractRules(), [name]: {...rule, required: event.currentTarget.checked}}})}/>{t("webAuto.required", "必填")}</label>
            </div>
          );
        }}</For>
        <Show when={ruleError()}><span role="alert" class="text-[11px] text-red-500">{ruleError()}</span></Show>
        <button type="button" class="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 dark:border-slate-700 dark:text-slate-300" onClick={() => {
          let index = Object.keys(extractRules()).length + 1;
          while (extractRules()[`field_${index}`]) index += 1;
          patch({extract_rules: {...extractRules(), [`field_${index}`]: {selectors: [], attr: "text", required: true}}});
        }}>+ {t("webAuto.addExtractRule", "添加提取规则")}</button>
        </div>
      </details>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.clickAction", "点击动作")}
        </summary>
        <div class="mt-2 grid gap-2">
        <Show when={clickAction()} fallback={(
          <button type="button" class="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 dark:border-slate-700 dark:text-slate-300" onClick={() => patch({click_action: {selectors: [], hover_first: false, timeout_ms: 10000, parse_json: true, required: true}})}>
            + {t("webAuto.addClickAction", "添加点击动作")}
          </button>
        )}>
          {(rule) => (
            <div class="grid gap-2">
              <label class={labelClass}>{t("webAuto.selectors", "选择器（每行一个）")}
                <textarea rows="2" class={areaClass} value={linesToText(rule().selectors)} onInput={(event) => updateClick({selectors: textToLines(event.currentTarget.value)})}/>
              </label>
              <div class="grid grid-cols-2 gap-2">
                <label class={labelClass}>{t("webAuto.urlPattern", "响应 URL 匹配")}
                  <input class={inputClass} value={rule().url_pattern ?? ""} onInput={(event) => updateClick({url_pattern: event.currentTarget.value || null})}/>
                </label>
                <label class={labelClass}>{t("webAuto.method", "HTTP 方法")}
                  <input class={inputClass} value={rule().method ?? ""} placeholder="POST" onInput={(event) => updateClick({method: event.currentTarget.value || null})}/>
                </label>
                <label class={labelClass}>{t("webAuto.timeout", "超时（毫秒）")}
                  <input type="number" min="1" class={inputClass} value={rule().timeout_ms ?? 10000} onInput={(event) => updateClick({timeout_ms: Math.max(1, Number(event.currentTarget.value) || 10000)})}/>
                </label>
                <label class={labelClass}>{t("webAuto.responseVar", "响应变量名")}
                  <input class={inputClass} value={rule().response_var ?? ""} onInput={(event) => updateClick({response_var: event.currentTarget.value || null})}/>
                </label>
              </div>
              <div class="flex flex-wrap gap-3">
                <label class={checkClass}><input type="checkbox" checked={rule().hover_first ?? false} onChange={(event) => updateClick({hover_first: event.currentTarget.checked})}/>{t("webAuto.hoverFirst", "先悬停")}</label>
                <label class={checkClass}><input type="checkbox" checked={rule().parse_json ?? true} onChange={(event) => updateClick({parse_json: event.currentTarget.checked})}/>{t("webAuto.parseJson", "解析 JSON")}</label>
                <label class={checkClass}><input type="checkbox" checked={rule().required ?? true} onChange={(event) => updateClick({required: event.currentTarget.checked})}/>{t("webAuto.required", "必填")}</label>
              </div>
              <button type="button" class="justify-self-start text-[11px] text-red-500" onClick={() => patch({click_action: null})}>{t("webAuto.removeClickAction", "移除点击动作")}</button>
            </div>
          )}
        </Show>
        </div>
      </details>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.cookies", "Cookie 策略")}
        </summary>
        <div class="mt-2 grid gap-2">
        <div class="flex flex-wrap gap-3">
          <label class={checkClass}><input type="checkbox" checked={props.node.cookies.load} onChange={(event) => updateCookies({load: event.currentTarget.checked})}/>{t("webAuto.load", "加载")}</label>
          <label class={checkClass}><input type="checkbox" checked={props.node.cookies.save} onChange={(event) => updateCookies({save: event.currentTarget.checked})}/>{t("webAuto.saveLabel", "保存")}</label>
        </div>
        <label class={labelClass}>{t("webAuto.domains", "域名（每行一个）")}
          <textarea rows="1" class={areaClass} value={linesToText(props.node.cookies.domains)} onInput={(event) => updateCookies({domains: textToLines(event.currentTarget.value)})}/>
        </label>
        <label class={labelClass}>{t("webAuto.names", "Cookie 名称（每行一个）")}
          <textarea rows="1" class={areaClass} value={linesToText(props.node.cookies.names)} onInput={(event) => updateCookies({names: textToLines(event.currentTarget.value)})}/>
        </label>
        <label class={labelClass}>{t("webAuto.requirePresent", "必须存在（每行一个）")}
          <textarea rows="1" class={areaClass} value={linesToText(props.node.cookies.require_present)} onInput={(event) => updateCookies({require_present: textToLines(event.currentTarget.value)})}/>
        </label>
        <label class={labelClass}>{t("webAuto.onMissing", "缺失时")}
          <select class={inputClass} value={props.node.cookies.on_missing} onChange={(event) => updateCookies({on_missing: event.currentTarget.value as WebAutoNode["cookies"]["on_missing"]})}>
            <option value="return_direct">return_direct</option>
            <option value="hold_for_human">hold_for_human</option>
            <option value="continue">continue</option>
          </select>
        </label>
        </div>
      </details>

      <details class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
        <summary class="cursor-pointer text-[11px] font-medium text-slate-500 outline-none dark:text-slate-400">
          {t("webAuto.localStorage", "本地存储策略")}
        </summary>
        <div class="mt-2 grid gap-2">
        <div class="flex flex-wrap gap-3">
          <label class={checkClass}><input type="checkbox" checked={props.node.local_storage.load} onChange={(event) => updateLocal({load: event.currentTarget.checked})}/>{t("webAuto.load", "加载")}</label>
          <label class={checkClass}><input type="checkbox" checked={props.node.local_storage.save} onChange={(event) => updateLocal({save: event.currentTarget.checked})}/>{t("webAuto.saveLabel", "保存")}</label>
          <label class={checkClass}><input type="checkbox" checked={props.node.local_storage.reload_after} onChange={(event) => updateLocal({reload_after: event.currentTarget.checked})}/>{t("webAuto.reloadAfter", "写入后刷新")}</label>
        </div>
        <label class={labelClass}>{t("webAuto.origins", "Origins（每行一个）")}
          <textarea rows="1" class={areaClass} value={linesToText(props.node.local_storage.origins)} onInput={(event) => updateLocal({origins: textToLines(event.currentTarget.value)})}/>
        </label>
        <label class={labelClass}>{t("webAuto.keys", "Keys（每行一个）")}
          <textarea rows="1" class={areaClass} value={linesToText(props.node.local_storage.keys)} onInput={(event) => updateLocal({keys: textToLines(event.currentTarget.value)})}/>
        </label>
        </div>
      </details>
    </div>
  );
}
