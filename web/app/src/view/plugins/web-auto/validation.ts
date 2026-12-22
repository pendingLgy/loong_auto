import type {
  ValidationIssue,
  WebAutoFlow,
  WebAutoManifest,
  WebAutoNode,
  WebAutoValidationResult,
} from "./types";

const NODE_ID_PATTERN = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const URL_PATTERN = /^https?:\/\//i;
const STRATEGIES = new Set(["retry", "return_direct"]);
const ON_MISSING = new Set(["return_direct", "hold_for_human", "continue"]);

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalize);
  if (value && typeof value === "object") {
    return Object.keys(value as Record<string, unknown>)
      .sort()
      .reduce<Record<string, unknown>>((result, key) => {
        result[key] = canonicalize((value as Record<string, unknown>)[key]);
        return result;
      }, {});
  }
  return value;
}

export function canonicalJson(value: unknown): string {
  return JSON.stringify(canonicalize(value));
}

export async function computeFlowHash(manifest: WebAutoManifest, flow: WebAutoFlow): Promise<string> {
  const payload = new TextEncoder().encode(canonicalJson({manifest, flow}));
  const digest = await crypto.subtle.digest("SHA-256", payload);
  const hex = Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
  return `sha256:${hex}`;
}

function issue(issues: ValidationIssue[], path: string, message: string, severity: "error" | "warning" = "error") {
  issues.push({path, message, severity});
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function validateStringArray(issues: ValidationIssue[], path: string, value: unknown) {
  if (!isStringArray(value)) {
    issue(issues, path, "必须是字符串数组");
    return;
  }
  if (value.some((item) => !item.trim())) {
    issue(issues, path, "数组元素不能为空");
  }
}

function validateNode(issues: ValidationIssue[], node: WebAutoNode, path: string) {
  if (!NODE_ID_PATTERN.test(node.node_id ?? "")) {
    issue(issues, `${path}.node_id`, "节点 ID 必须匹配 ^[A-Za-z_][A-Za-z0-9_]{0,63}$");
  }
  if (!node.node_name?.trim()) issue(issues, `${path}.node_name`, "节点名称不能为空");
  if (node.url && !URL_PATTERN.test(node.url) && !node.url.startsWith("/")) {
    issue(issues, `${path}.url`, "节点 URL 必须以 http://、https:// 或 / 开头");
  }
  if (node.fill_rules && typeof node.fill_rules === "object") {
    for (const [name, rule] of Object.entries(node.fill_rules)) {
      const rulePath = `${path}.fill_rules.${name}`;
      if (!name.trim()) issue(issues, rulePath, "规则名称不能为空");
      if (!rule || typeof rule !== "object") {
        issue(issues, rulePath, "填充规则格式不合法");
        continue;
      }
      if (!Array.isArray(rule.selectors) || rule.selectors.length === 0) {
        issue(issues, `${rulePath}.selectors`, "selectors 不能为空");
      } else if (rule.selectors.some((selector) => typeof selector !== "string" || !selector.trim())) {
        issue(issues, `${rulePath}.selectors`, "selectors 必须是非空字符串数组");
      }
      if (typeof rule.value !== "string") issue(issues, `${rulePath}.value`, "value 必须是字符串");
    }
  }
  if (node.extract_rules && typeof node.extract_rules === "object") {
    for (const [name, rule] of Object.entries(node.extract_rules)) {
      const rulePath = `${path}.extract_rules.${name}`;
      if (!name.trim()) issue(issues, rulePath, "规则名称不能为空");
      if (!rule || typeof rule !== "object") {
        issue(issues, rulePath, "提取规则格式不合法");
        continue;
      }
      if (!Array.isArray(rule.selectors) || rule.selectors.length === 0) {
        issue(issues, `${rulePath}.selectors`, "selectors 不能为空");
      } else if (rule.selectors.some((selector) => typeof selector !== "string" || !selector.trim())) {
        issue(issues, `${rulePath}.selectors`, "selectors 必须是非空字符串数组");
      }
      if (rule.attr !== undefined && !["text", "html", "value", "other"].includes(rule.attr)) {
        issue(issues, `${rulePath}.attr`, "attr 必须是 text、html、value 或 other");
      }
      if (rule.transform !== undefined && rule.transform !== null && !["trim", "lower", "upper"].includes(rule.transform)) {
        issue(issues, `${rulePath}.transform`, "transform 必须是 trim、lower、upper 或 null");
      }
    }
  }
  if (node.click_action) {
    const clickPath = `${path}.click_action`;
    if (!Array.isArray(node.click_action.selectors) || node.click_action.selectors.length === 0) {
      issue(issues, `${clickPath}.selectors`, "selectors 不能为空");
    }
    if (node.click_action.timeout_ms !== undefined && (!Number.isFinite(node.click_action.timeout_ms) || node.click_action.timeout_ms <= 0)) {
      issue(issues, `${clickPath}.timeout_ms`, "timeout_ms 必须大于 0");
    }
    if (node.click_action.parent_click_selectors !== undefined && node.click_action.parent_click_selectors !== null) {
      validateStringArray(issues, `${clickPath}.parent_click_selectors`, node.click_action.parent_click_selectors);
    }
  }
  if (!STRATEGIES.has(node.on_failure?.strategy)) {
    issue(issues, `${path}.on_failure.strategy`, "strategy 必须是 retry 或 return_direct");
  }
  if (!Number.isInteger(node.on_failure?.retry_count) || node.on_failure.retry_count < 0) {
    issue(issues, `${path}.on_failure.retry_count`, "retry_count 必须是非负整数");
  }
  if (node.cookies) {
    validateStringArray(issues, `${path}.cookies.domains`, node.cookies.domains);
    validateStringArray(issues, `${path}.cookies.names`, node.cookies.names);
    validateStringArray(issues, `${path}.cookies.require_present`, node.cookies.require_present);
    if (!ON_MISSING.has(node.cookies.on_missing)) {
      issue(issues, `${path}.cookies.on_missing`, "on_missing 必须是 return_direct、hold_for_human 或 continue");
    }
  }
  if (node.local_storage) {
    validateStringArray(issues, `${path}.local_storage.origins`, node.local_storage.origins);
    validateStringArray(issues, `${path}.local_storage.keys`, node.local_storage.keys);
  }
}

export function validateFlow(flow: WebAutoFlow, manifest: WebAutoManifest): WebAutoValidationResult {
  const issues: ValidationIssue[] = [];
  if (!flow.flow_name?.trim()) issue(issues, "flow_name", "流程名称不能为空");
  if (!flow.version?.trim()) issue(issues, "version", "流程版本不能为空");
  if (manifest.version && flow.version && manifest.version !== flow.version) {
    issue(issues, "version", "manifest.version 与 flow.version 不一致");
  }
  if (!flow.web_url?.trim()) {
    issue(issues, "web_url", "流程入口 web_url 不能为空");
  } else if (!URL_PATTERN.test(flow.web_url.trim())) {
    issue(issues, "web_url", "web_url 必须以 http:// 或 https:// 开头");
  }
  if (flow.description !== undefined && typeof flow.description !== "string") {
    issue(issues, "description", "description 必须是字符串");
  }
  if (!flow.speed || !Number.isFinite(flow.speed.speed) || flow.speed.speed <= 0) {
    issue(issues, "speed.speed", "速度倍率必须大于 0");
  }
  if (!Number.isFinite(flow.speed?.action_delay_ms) || flow.speed.action_delay_ms < 0) {
    issue(issues, "speed.action_delay_ms", "动作延迟必须是非负数");
  }
  if (!Number.isFinite(flow.speed?.after_delay_ms) || flow.speed.after_delay_ms < 0) {
    issue(issues, "speed.after_delay_ms", "节点收口延迟必须是非负数");
  }
  if (!flow.session_persistence?.storage_dir?.trim()) {
    issue(issues, "session_persistence.storage_dir", "session storage_dir 不能为空");
  }
  if (!Number.isFinite(flow.session_persistence?.cookie_ttl_seconds) || flow.session_persistence.cookie_ttl_seconds < 0) {
    issue(issues, "session_persistence.cookie_ttl_seconds", "cookie_ttl_seconds 必须是非负数");
  }
  validateStringArray(issues, "session_persistence.default_domain_allowlist", flow.session_persistence?.default_domain_allowlist ?? []);

  if (!Array.isArray(flow.nodes)) {
    issue(issues, "nodes", "nodes 必须是数组");
  } else {
    const seen = new Set<string>();
    flow.nodes.forEach((node, index) => {
      const path = `nodes[${index}]`;
      if (node.node_id && seen.has(node.node_id)) {
        issue(issues, `${path}.node_id`, `节点 ID 重复: ${node.node_id}`);
      }
      if (node.node_id) seen.add(node.node_id);
      validateNode(issues, node, path);
    });
  }
  return {valid: issues.every((item) => item.severity !== "error"), issues};
}
