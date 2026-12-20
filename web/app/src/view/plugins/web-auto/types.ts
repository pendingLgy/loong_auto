/** Web 自动化插件的声明式流程、草稿与版本类型。 */

export type WebAutoNodeAction =
  | "open_page"
  | "capture_nodes"
  | "fill_node"
  | "select_option"
  | "click_node"
  | "wait_visible"
  | "end_flow";

export type WebAutoNodeKind = "action" | "branch" | "group";
export type FieldType = "text" | "number" | "select" | "checkbox" | "radio" | "date" | "button";
export type OnError = "abort" | "skip" | "review";
export type EdgeKind = "next" | "pass" | "fail";

export interface WebAutoTarget {
  ref?: string;
  selector_priority?: string[];
  testid?: string;
  role?: { role: string; name?: string; exact?: boolean };
  label?: string;
  css?: string;
  frame_path?: string[];
  field_type?: FieldType;
}

export interface WebAutoDomScope {
  prompt?: string;
  root_selectors?: string[];
  include_roles_or_tags?: string[];
  exclude_selectors?: string[];
  attribute_allowlist?: string[];
  max_nodes?: number;
}

export interface WebAutoPolicy {
  timeout_ms?: number;
  max_retries?: number;
  backoff_ms?: number;
  interaction_fallback?: "native_only" | "native_then_dom";
  on_error?: OnError;
}

export interface WebAutoNode {
  id: string;
  /** 节点别名；可在连线引用和画布中优先展示。 */
  alias?: string;
  name: string;
  kind: WebAutoNodeKind;
  action_id?: WebAutoNodeAction;
  params?: Record<string, unknown>;
  target?: WebAutoTarget;
  dom_scope?: WebAutoDomScope;
  save_as?: Record<string, string>;
  policy?: WebAutoPolicy;
  enabled?: boolean;
}

export interface WebAutoEdge {
  id: string;
  from: string;
  to: string;
  when?: string;
  kind?: EdgeKind;
}

export interface WebAutoFlow {
  alias?: string;
  nodes: WebAutoNode[];
  edges: WebAutoEdge[];
  cleanup?: WebAutoNode[];
  defaults?: Record<string, unknown>;
  inputs?: Record<string, unknown>;
  outputs?: Record<string, unknown>;
}

export interface WebAutoCanvas {
  viewport?: { x: number; y: number; zoom: number };
  positions?: Record<string, { x: number; y: number }>;
  edge_waypoints?: Record<string, unknown>;
  collapsed_groups?: string[];
}

export interface WebAutoManifest {
  id: string;
  name: string;
  version: string;
  description?: string;
  inputs?: Record<string, unknown>;
  outputs?: Record<string, unknown>;
  risk?: "low" | "medium" | "high";
  policy?: WebAutoPolicy;
}

export interface ValidationIssue {
  path: string;
  message: string;
  severity: "error" | "warning";
}

export interface WebAutoValidationResult {
  valid: boolean;
  issues: ValidationIssue[];
}

export interface WebAutoDraftMeta {
  draft_rev: number;
  base_version: string | null;
  updated_at: string;
  last_validation?: WebAutoValidationResult | null;
}

export interface WebAutoDraftState {
  meta: WebAutoDraftMeta;
  flow: WebAutoFlow;
  canvas: WebAutoCanvas;
}

export interface WebAutoCurrent {
  version: string;
  flow_hash: string;
}

export interface WebAutoVersionSnapshot {
  manifest: WebAutoManifest;
  flow: WebAutoFlow;
  checksum: string;
}

export interface WebAutoRunReceipt {
  run_id: string;
  plugin_id: string;
  version: string | null;
  draft: boolean;
  status: "success" | "failed" | "review" | "dry_run";
  started_at: string;
  finished_at: string;
  outputs?: Record<string, unknown>;
  failed_step_id?: string | null;
  artifact_refs?: string[];
}

export interface WebAutoRunStep {
  step_id: string;
  node_id: string;
  action_id: string;
  status: "success" | "failed" | "skipped" | "needs_review";
  started_at: string;
  finished_at: string;
  error?: string;
}

export interface WebAutoRunRecord {
  receipt: WebAutoRunReceipt;
  steps: WebAutoRunStep[];
}

export interface WebAutoProject {
  manifest: WebAutoManifest;
  current: WebAutoCurrent | null;
  draft: WebAutoDraftState;
  versions: Record<string, WebAutoVersionSnapshot>;
  runs: WebAutoRunRecord[];
}

export interface WebAutoCompiledPlan {
  plugin_id: string;
  alias?: string;
  version: string | null;
  flow_hash: string;
  nodes: WebAutoNode[];
  cleanup: WebAutoNode[];
}
