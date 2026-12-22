/** Web 自动化插件的配置模型，与 local auto_model.py 保持一致。 */

export type WebAutoFailureStrategy = "retry" | "return_direct";

export interface WebAutoFieldRule {
  selectors: string[];
  attr: "text" | "html" | "value" | "other";
  transform?: "trim" | "lower" | "upper" | null;
  required: boolean;
}

export interface WebAutoFillRule {
  selectors: string[];
  value: string;
  clear_first: boolean;
  required: boolean;
  secret: boolean;
}

export interface WebAutoClickActionRule {
  selectors: string[];
  hover_first?: boolean;
  url_pattern?: string | null;
  method?: string | null;
  timeout_ms?: number;
  parse_json?: boolean;
  required?: boolean;
  response_var?: string | null;
  parent_click_selectors?: string[] | null;
}

export interface WebAutoFailurePolicy {
  strategy: WebAutoFailureStrategy;
  retry_count: number;
}

export interface WebAutoCookiePolicy {
  load: boolean;
  save: boolean;
  domains: string[];
  names: string[];
  require_present: string[];
  on_missing: "return_direct" | "hold_for_human" | "continue";
}

export interface WebAutoLocalStoragePolicy {
  load: boolean;
  save: boolean;
  origins: string[];
  keys: string[];
  reload_after: boolean;
}

/** auto_model.FlowNodeConfig */
export interface WebAutoNode {
  node_id: string;
  node_name: string;
  url?: string | null;
  reload: boolean;
  fill_rules?: Record<string, WebAutoFillRule> | null;
  extract_rules?: Record<string, WebAutoFieldRule> | null;
  click_action?: WebAutoClickActionRule | null;
  extract_prompt?: string | null;
  continue_on_success: boolean;
  on_failure: WebAutoFailurePolicy;
  cookies: WebAutoCookiePolicy;
  local_storage: WebAutoLocalStoragePolicy;
}

/** auto_model.FlowSpeedConfig */
export interface WebAutoFlowSpeed {
  speed: number;
  action_delay_ms: number;
  after_delay_ms: number;
}

/** auto_model.SessionPersistenceConfig */
export interface WebAutoSessionPersistence {
  storage_dir: string;
  default_domain_allowlist: string[];
  cookie_ttl_seconds: number;
  atomic_write: boolean;
}

/** auto_model.FlowConfig */
export interface WebAutoFlow {
  flow_name: string;
  version: string;
  description: string;
  web_url: string;
  session_persistence: WebAutoSessionPersistence;
  speed: WebAutoFlowSpeed;
  nodes: WebAutoNode[];
}

export interface WebAutoManifest {
  id: string;
  name: string;
  version: string;
  description?: string;
  inputs?: Record<string, unknown>;
  outputs?: Record<string, unknown>;
  risk?: "low" | "medium" | "high";
  policy?: Record<string, unknown>;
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
  status: string;
  started_at: string;
  finished_at: string;
  outputs?: Record<string, unknown>;
  failed_step_id?: string | null;
  artifact_refs?: string[];
}

export interface WebAutoRunStep {
  step_id: string;
  node_id: string;
  action_id?: string;
  status: string;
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
