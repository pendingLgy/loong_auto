import type {
  WebAutoDomScope,
  WebAutoFlow,
  WebAutoManifest,
  WebAutoNodeAction,
  WebAutoPolicy,
  WebAutoProject,
} from "./types";

export interface WebAutoActionDefinition {
  id: WebAutoNodeAction;
  label: string;
  description: string;
  defaultParams: Record<string, unknown>;
  requiresTarget: boolean;
  usesDomScope: boolean;
  fieldType?: string;
  terminal?: boolean;
}

export const WEB_AUTO_PLUGIN_ID = "web-auto-demo";

export const DEFAULT_POLICY: WebAutoPolicy = {
  timeout_ms: 15000,
  max_retries: 1,
  backoff_ms: 500,
  interaction_fallback: "native_then_dom",
  on_error: "abort",
};

export const DEFAULT_DOM_SCOPE: WebAutoDomScope = {
  prompt: "",
  root_selectors: [],
  include_roles_or_tags: [],
  exclude_selectors: ["nav", "aside", "[aria-hidden='true']"],
  attribute_allowlist: ["name", "aria-label", "placeholder", "data-testid"],
  max_nodes: 30,
};

export const WEB_AUTO_ACTIONS: WebAutoActionDefinition[] = [
  {
    id: "open_page",
    label: "打开页面",
    description: "打开目标 URL，作为流程入口",
    defaultParams: { url: "https://example.com" },
    requiresTarget: false,
    usesDomScope: false,
  },
  {
    id: "capture_nodes",
    label: "抓取页面控件",
    description: "按 dom_scope 剪枝并抓取可交互节点",
    defaultParams: {},
    requiresTarget: false,
    usesDomScope: true,
  },
  {
    id: "fill_node",
    label: "填写输入框",
    description: "向目标输入框填入值",
    defaultParams: { value: "" },
    requiresTarget: true,
    usesDomScope: false,
    fieldType: "text",
  },
  {
    id: "select_option",
    label: "选择选项",
    description: "选择下拉框或单选项",
    defaultParams: { option: "" },
    requiresTarget: true,
    usesDomScope: false,
    fieldType: "select",
  },
  {
    id: "click_node",
    label: "点击节点",
    description: "点击目标按钮或链接",
    defaultParams: {},
    requiresTarget: true,
    usesDomScope: false,
    fieldType: "button",
  },
  {
    id: "wait_visible",
    label: "等待可见",
    description: "等待目标节点进入可见状态",
    defaultParams: {},
    requiresTarget: true,
    usesDomScope: false,
  },
  {
    id: "end_flow",
    label: "终止流程",
    description: "结束当前流程，不再执行后续节点",
    defaultParams: {status: "success"},
    requiresTarget: false,
    usesDomScope: false,
    terminal: true,
  },
];

export function actionDefinition(actionId: string | undefined): WebAutoActionDefinition | undefined {
  return WEB_AUTO_ACTIONS.find((action) => action.id === actionId);
}

export function defaultManifest(): WebAutoManifest {
  return {
    id: WEB_AUTO_PLUGIN_ID,
    name: "Web 自动化流程",
    version: "1.0.0",
    description: "声明式页面流程编排示例",
    inputs: {},
    outputs: {},
    risk: "medium",
    policy: { ...DEFAULT_POLICY },
  };
}

export function defaultFlow(): WebAutoFlow {
  return {
    nodes: [],
    edges: [],
    cleanup: [],
    defaults: {},
    inputs: {},
    outputs: {},
  };
}

export function defaultCanvas(): { viewport: { x: number; y: number; zoom: number }; positions: Record<string, { x: number; y: number }>; edge_waypoints: Record<string, unknown>; collapsed_groups: string[] } {
  return {
    viewport: { x: 0, y: 0, zoom: 1 },
    positions: {},
    edge_waypoints: {},
    collapsed_groups: [],
  };
}

export function defaultProject(): WebAutoProject {
  const manifest = defaultManifest();
  const now = new Date().toISOString();
  return {
    manifest,
    current: null,
    draft: {
      meta: { draft_rev: 0, base_version: null, updated_at: now, last_validation: null },
      flow: defaultFlow(),
      canvas: defaultCanvas(),
    },
    versions: {},
    runs: [],
  };
}

export function nextNodeId(flow: WebAutoFlow, actionId: string): string {
  const base = `n_${actionId}`;
  let index = 1;
  const existing = new Set(flow.nodes.map((node) => node.id));
  while (existing.has(`${base}_${index}`)) index += 1;
  return `${base}_${index}`;
}

export function nextEdgeId(flow: WebAutoFlow): string {
  const existing = new Set(flow.edges.map((edge) => edge.id));
  let index = 1;
  while (existing.has(`edge_${index}`)) index += 1;
  return `edge_${index}`;
}
