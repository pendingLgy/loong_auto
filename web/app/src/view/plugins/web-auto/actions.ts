import type {
  WebAutoCookiePolicy,
  WebAutoFailurePolicy,
  WebAutoFlow,
  WebAutoFlowSpeed,
  WebAutoLocalStoragePolicy,
  WebAutoManifest,
  WebAutoNode,
  WebAutoProject,
  WebAutoSessionPersistence,
} from "./types";

export const WEB_AUTO_PLUGIN_ID = "web-auto-demo";

export function defaultFailurePolicy(): WebAutoFailurePolicy {
  return {strategy: "return_direct", retry_count: 0};
}

export function defaultCookiePolicy(): WebAutoCookiePolicy {
  return {load: false, save: false, domains: [], names: [], require_present: [], on_missing: "return_direct"};
}

export function defaultLocalStoragePolicy(): WebAutoLocalStoragePolicy {
  return {load: false, save: false, origins: [], keys: [], reload_after: false};
}

export function defaultFlowSpeed(): WebAutoFlowSpeed {
  return {speed: 1.0, action_delay_ms: 1000, after_delay_ms: 1000};
}

export function defaultSessionPersistence(): WebAutoSessionPersistence {
  return {storage_dir: "./session_cookies", default_domain_allowlist: [], cookie_ttl_seconds: 3600, atomic_write: true};
}

export function defaultManifest(): WebAutoManifest {
  return {
    id: WEB_AUTO_PLUGIN_ID,
    name: "Web 自动化流程",
    version: "1.0.0",
    description: "",
    inputs: {},
    outputs: {},
    risk: "medium",
  };
}

export function defaultFlow(name = "Web 自动化流程", version = "1.0.0"): WebAutoFlow {
  return {
    flow_name: name,
    version,
    description: "",
    web_url: "",
    session_persistence: defaultSessionPersistence(),
    speed: defaultFlowSpeed(),
    nodes: [],
  };
}

export function defaultProject(): WebAutoProject {
  const manifest = defaultManifest();
  const now = new Date().toISOString();
  return {
    manifest,
    current: null,
    draft: {
      meta: {draft_rev: 0, base_version: null, updated_at: now, last_validation: null},
      flow: defaultFlow(manifest.name, manifest.version),
    },
    versions: {},
    runs: [],
  };
}

export function nextNodeId(flow: WebAutoFlow): string {
  const existing = new Set(flow.nodes.map((node) => node.node_id));
  let index = flow.nodes.length + 1;
  while (existing.has(`n_node_${index}`)) index += 1;
  return `n_node_${index}`;
}

export function defaultNode(index: number): WebAutoNode {
  return {
    node_id: `n_node_${index}`,
    node_name: `节点 ${index}`,
    url: "",
    reload: false,
    fill_rules: {},
    extract_rules: {},
    click_action: null,
    extract_prompt: "",
    continue_on_success: true,
    on_failure: defaultFailurePolicy(),
    cookies: defaultCookiePolicy(),
    local_storage: defaultLocalStoragePolicy(),
  };
}
