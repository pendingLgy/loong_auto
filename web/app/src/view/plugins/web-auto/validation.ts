import type {
  ValidationIssue,
  WebAutoCompiledPlan,
  WebAutoFlow,
  WebAutoManifest,
  WebAutoNode,
  WebAutoValidationResult,
} from "./types";
import { actionDefinition } from "./actions";

const NODE_ID_PATTERN = /^[a-z][a-z0-9_]{1,63}$/;
const SEMVER_PATTERN = /^\d+\.\d+\.\d+$/;
const VARIABLE_PATTERN = /^(defaults|inputs|secrets|vars)\.[A-Za-z_][A-Za-z0-9_./-]*$/;
const FORBIDDEN_SCOPE_PROMPT = /(密码|口令|password|secret|api[_-]?key|token|金额|余额|转账)/i;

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

function validateVariableReference(issues: ValidationIssue[], path: string, value: unknown) {
  if (typeof value !== "string") {
    if (Array.isArray(value)) value.forEach((item, index) => validateVariableReference(issues, `${path}[${index}]`, item));
    return;
  }
  if (!/^(defaults|inputs|secrets|vars)\./.test(value)) return;
  if (!VARIABLE_PATTERN.test(value)) {
    issue(issues, path, `变量引用格式不合法: ${value}`);
  }
}

function validateVariableExpression(issues: ValidationIssue[], path: string, value: string) {
  const references = value.match(/(?:defaults|inputs|secrets|vars)\.[A-Za-z_][A-Za-z0-9_./-]*/g) ?? [];
  for (const reference of references) {
    if (!VARIABLE_PATTERN.test(reference)) {
      issue(issues, path, `变量引用格式不合法: ${reference}`);
    }
  }
}

function validateNode(issues: ValidationIssue[], flow: WebAutoFlow, node: WebAutoNode, path: string, isCleanup = false) {
  if (!NODE_ID_PATTERN.test(node.id)) {
    issue(issues, `${path}.id`, "节点 id 必须匹配 ^[a-z][a-z0-9_]{1,63}$");
  }
  if (!node.name?.trim()) issue(issues, `${path}.name`, "节点名称不能为空");
  if (node.alias !== undefined && !node.alias.trim()) issue(issues, `${path}.alias`, "节点别名不能为空");
  if (node.alias && node.alias.trim().length > 80) issue(issues, `${path}.alias`, "节点别名不能超过 80 字符");
  if (!["action", "branch", "group"].includes(node.kind)) {
    issue(issues, `${path}.kind`, "节点 kind 必须是 action、branch 或 group");
  }
  if (node.kind === "action") {
    const action = actionDefinition(node.action_id ?? "");
    if (!action) {
      issue(issues, `${path}.action_id`, `引用不存在的动作: ${node.action_id ?? ""}`);
    } else {
      if (action.requiresTarget) {
        const target = node.target;
        const hasLocator = Boolean(target?.testid || target?.css || target?.label || target?.role?.role);
        if (!hasLocator) {
          issue(issues, `${path}.target`, `${action.label} 至少需要一个 target 定位字段`);
        }
      }
      if (action.usesDomScope && node.dom_scope?.prompt && node.dom_scope.prompt.length > 300) {
        issue(issues, `${path}.dom_scope.prompt`, "dom_scope.prompt 不能超过 300 字符");
      }
    }
  }
  const scope = node.dom_scope;
  if (scope) {
    if (scope.prompt && scope.prompt.length > 300) issue(issues, `${path}.dom_scope.prompt`, "dom_scope.prompt 不能超过 300 字符");
    if (scope.prompt && FORBIDDEN_SCOPE_PROMPT.test(scope.prompt)) {
      issue(issues, `${path}.dom_scope.prompt`, "prompt 不得包含明文凭证、金额阈值或跨站点逻辑");
    }
    if (scope.max_nodes !== undefined && (scope.max_nodes < 1 || scope.max_nodes > 100)) {
      issue(issues, `${path}.dom_scope.max_nodes`, "dom_scope.max_nodes 必须在 1 到 100 之间");
    }
  }
  if (node.policy?.timeout_ms !== undefined && node.policy.timeout_ms < 1) issue(issues, `${path}.policy.timeout_ms`, "timeout_ms 必须大于 0");
  if (node.policy?.max_retries !== undefined && node.policy.max_retries < 0) issue(issues, `${path}.policy.max_retries`, "max_retries 不能小于 0");
  if (node.params) validateVariableReference(issues, `${path}.params`, node.params);
  if (node.save_as) validateVariableReference(issues, `${path}.save_as`, node.save_as);
  if (!isCleanup) {
    if (node.target?.frame_path && node.target.frame_path.length > 8) {
      issue(issues, `${path}.target.frame_path`, "frame_path 层级过多", "warning");
    }
  }
}

export function validateFlow(flow: WebAutoFlow, manifest: WebAutoManifest): WebAutoValidationResult {
  const issues: ValidationIssue[] = [];
  if (!manifest.id?.trim()) issue(issues, "manifest.id", "manifest.id 不能为空");
  if (!SEMVER_PATTERN.test(manifest.version)) issue(issues, "manifest.version", "version 必须是 x.y.z 格式");
  if (flow.alias !== undefined && !flow.alias.trim()) issue(issues, "alias", "流程别名不能为空");

  const ids = new Set<string>();
  const aliasToId = new Map<string, string>();
  for (const [index, node] of flow.nodes.entries()) {
    if (ids.has(node.id)) issue(issues, `nodes[${index}].id`, `节点 id 重复: ${node.id}`);
    ids.add(node.id);
    validateNode(issues, flow, node, `nodes[${index}]`);
  }
  for (const [index, node] of flow.nodes.entries()) {
    const alias = node.alias?.trim();
    if (!alias) continue;
    if (aliasToId.has(alias)) issue(issues, `nodes[${index}].alias`, `节点别名重复: ${alias}`);
    if (ids.has(alias)) issue(issues, `nodes[${index}].alias`, `节点别名不能与节点 id 相同: ${alias}`);
    aliasToId.set(alias, node.id);
  }
  if (!flow.nodes.some((node) => node.enabled !== false && node.kind !== "group")) {
    issue(issues, "nodes", "至少需要一个启用的节点");
  }

  const cleanupIds = new Set<string>();
  for (const [index, node] of (flow.cleanup ?? []).entries()) {
    if (cleanupIds.has(node.id) || ids.has(node.id)) issue(issues, `cleanup[${index}].id`, `节点 id 重复: ${node.id}`);
    cleanupIds.add(node.id);
    validateNode(issues, flow, node, `cleanup[${index}]`, true);
  }

  const edgeIds = new Set<string>();
  const incoming = new Map<string, number>();
  const resolveNodeRef = (ref: string) => ids.has(ref) ? ref : aliasToId.get(ref);
  for (const [index, edge] of flow.edges.entries()) {
    if (edgeIds.has(edge.id)) issue(issues, `edges[${index}].id`, `连线 id 重复: ${edge.id}`);
    edgeIds.add(edge.id);
    const fromId = resolveNodeRef(edge.from);
    const toId = resolveNodeRef(edge.to);
    if (!fromId) issue(issues, `edges[${index}].from`, `连线起点不存在: ${edge.from}`);
    if (!toId) issue(issues, `edges[${index}].to`, `连线终点不存在: ${edge.to}`);
    if (!["next", "pass", "fail"].includes(edge.kind ?? "next")) issue(issues, `edges[${index}].kind`, "连线 kind 必须是 next、pass 或 fail");
    if (edge.when) validateVariableExpression(issues, `edges[${index}].when`, edge.when);
    if (toId) incoming.set(toId, (incoming.get(toId) ?? 0) + 1);
  }
  const terminalIds = new Set(
    flow.nodes.filter((node) => node.action_id === "end_flow").map((node) => node.id),
  );
  for (const [index, edge] of flow.edges.entries()) {
    const fromId = resolveNodeRef(edge.from);
    if (fromId && terminalIds.has(fromId)) {
      issue(issues, `edges[${index}].from`, "终止节点不能有后续连线");
    }
  }

  const enabledNodes = flow.nodes.filter((node) => node.enabled !== false && node.kind !== "group");
  const enabledIds = new Set(enabledNodes.map((node) => node.id));
  const adjacency = new Map<string, string[]>();
  for (const edge of flow.edges) {
    const fromId = resolveNodeRef(edge.from);
    const toId = resolveNodeRef(edge.to);
    if (!fromId || !toId || !enabledIds.has(fromId) || !enabledIds.has(toId)) continue;
    adjacency.set(fromId, [...(adjacency.get(fromId) ?? []), toId]);
  }

  const state = new Map<string, "visiting" | "visited">();
  const hasCycle = (nodeId: string): boolean => {
    const current = state.get(nodeId);
    if (current === "visiting") return true;
    if (current === "visited") return false;
    state.set(nodeId, "visiting");
    for (const next of adjacency.get(nodeId) ?? []) {
      if (hasCycle(next)) return true;
    }
    state.set(nodeId, "visited");
    return false;
  };
  for (const node of enabledNodes) {
    if (hasCycle(node.id)) {
      issue(issues, "edges", "流程存在非法环路");
      break;
    }
  }

  const roots = enabledNodes.filter((node) => (incoming.get(node.id) ?? 0) === 0);
  if (roots.length === 0 && enabledNodes.length > 0) issue(issues, "edges", "没有可到达的入口节点");
  const reachable = new Set<string>();
  const visit = (nodeId: string) => {
    if (reachable.has(nodeId)) return;
    reachable.add(nodeId);
    for (const next of adjacency.get(nodeId) ?? []) visit(next);
  };
  roots.forEach((node) => visit(node.id));
  for (const node of enabledNodes) {
    if (!reachable.has(node.id)) issue(issues, `nodes.${node.id}`, "节点不可从入口到达");
  }

  return {valid: !issues.some((item) => item.severity === "error"), issues};
}

export function compileFlow(flow: WebAutoFlow, manifest: WebAutoManifest, version: string | null, flowHash: string): WebAutoCompiledPlan {
  const stripNode = (node: WebAutoNode): WebAutoNode => ({
    id: node.id,
    alias: node.alias,
    name: node.name,
    kind: node.kind,
    action_id: node.action_id,
    params: node.params ? JSON.parse(JSON.stringify(node.params)) : undefined,
    target: node.target ? JSON.parse(JSON.stringify(node.target)) : undefined,
    dom_scope: node.dom_scope ? JSON.parse(JSON.stringify(node.dom_scope)) : undefined,
    save_as: node.save_as ? JSON.parse(JSON.stringify(node.save_as)) : undefined,
    policy: node.policy ? JSON.parse(JSON.stringify(node.policy)) : undefined,
  });
  return {
    plugin_id: manifest.id,
    alias: flow.alias,
    version,
    flow_hash: flowHash,
    nodes: flow.nodes.filter((node) => node.enabled !== false && node.kind !== "group").map(stripNode),
    cleanup: (flow.cleanup ?? []).filter((node) => node.enabled !== false && node.kind !== "group").map(stripNode),
  };
}
