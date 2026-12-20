import type {
  WebAutoCanvas,
  WebAutoFlow,
  WebAutoManifest,
  WebAutoProject,
  WebAutoRunRecord,
  WebAutoVersionSnapshot,
} from "./types";
import { defaultFlow, defaultProject } from "./actions";

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function normalizeWebAutoProject(project: Partial<WebAutoProject>): WebAutoProject {
  const fallback = defaultProject();
  return {
    manifest: {...fallback.manifest, ...(project.manifest ?? {})},
    current: project.current ?? null,
    draft: {
      meta: {...fallback.draft.meta, ...(project.draft?.meta ?? {})},
      flow: project.draft?.flow ?? fallback.draft.flow,
      canvas: project.draft?.canvas ?? fallback.draft.canvas,
    },
    versions: project.versions ?? {},
    runs: project.runs ?? [],
  };
}

export function createWebAutoProject(name = "新自动化流程"): WebAutoProject {
  const project = defaultProject();
  const id = `web-auto-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
  project.manifest = {...project.manifest, id, name, version: "1.0.0"};
  project.draft.flow = {...defaultFlow(), alias: name};
  project.draft.meta.updated_at = new Date().toISOString();
  return project;
}

export interface DraftSaveResult {
  project: WebAutoProject;
  saved: boolean;
  conflict?: boolean;
}

export function saveWebAutoDraft(
  project: WebAutoProject,
  flow: WebAutoFlow,
  canvas: WebAutoCanvas,
  expectedRevision: number,
): DraftSaveResult {
  if (project.draft.meta.draft_rev !== expectedRevision) {
    return {project, saved: false, conflict: true};
  }
  const next = normalizeWebAutoProject(clone(project));
  next.draft.flow = clone(flow);
  next.draft.canvas = clone(canvas);
  next.draft.meta = {
    ...next.draft.meta,
    draft_rev: expectedRevision + 1,
    updated_at: new Date().toISOString(),
    base_version: next.current?.version ?? null,
  };
  return {project: next, saved: true};
}

export function publishWebAutoVersion(
  project: WebAutoProject,
  flow: WebAutoFlow,
  manifest: WebAutoManifest,
  version: string,
  checksum: string,
): WebAutoProject {
  const next = normalizeWebAutoProject(clone(project));
  const snapshot: WebAutoVersionSnapshot = {
    manifest: {...manifest, version},
    flow: clone(flow),
    checksum,
  };
  next.manifest = {...manifest, version};
  next.versions[version] = snapshot;
  next.current = {version, flow_hash: checksum};
  return next;
}

export function selectWebAutoVersion(project: WebAutoProject, version: string): WebAutoProject | null {
  const snapshot = project.versions[version];
  if (!snapshot) return null;
  const next = normalizeWebAutoProject(clone(project));
  next.current = {version, flow_hash: snapshot.checksum};
  return next;
}

export function appendWebAutoRun(project: WebAutoProject, run: WebAutoRunRecord): WebAutoProject {
  const next = normalizeWebAutoProject(clone(project));
  next.runs = [run, ...next.runs].slice(0, 50);
  return next;
}

export function makeWebAutoRunId(draft: boolean): string {
  return `${draft ? "draft" : "run"}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}
