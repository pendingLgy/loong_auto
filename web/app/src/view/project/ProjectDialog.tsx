import { Show, createSignal } from "solid-js";
import type { WorkspaceDialogController, WorkspaceSaveData } from "@loong/ui";
import { WorkspaceDialog } from "@loong/ui";

import {DirectoryBrowserDialog} from "./DirectoryBrowserDialog";


export interface ProjectDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialData?: WorkspaceSaveData;
  onInit?: (data: WorkspaceSaveData) => void;
  onCancel?: () => void;
  onSave?: (data: WorkspaceSaveData) => void | Promise<void>;
  nameMaxLength?: number;
  ref?: (controller: WorkspaceDialogController) => void;
}

/** 应用侧工作区弹窗。 */
export function ProjectDialog(props: ProjectDialogProps) {
  const [browserOpen, setBrowserOpen] = createSignal(false);
  let resolveChoice: ((path: string | null) => void) | null = null;

  const chooseWorkspace = () => new Promise<string | null>((resolve) => {
    resolveChoice = resolve;
    setBrowserOpen(true);
  });

  const finishChoice = (path: string | null) => {
    setBrowserOpen(false);
    const resolve = resolveChoice;
    resolveChoice = null;
    resolve?.(path);
  };

  return (
    <Show when={props.open}>
      <WorkspaceDialog
        open
        onOpenChange={(open) => {
          if (!open) props.onOpenChange(false);
        }}
        initialData={props.initialData}
        onInit={props.onInit}
        onCancel={props.onCancel}
        onSave={props.onSave}
        onChooseWorkspace={chooseWorkspace}
        nameMaxLength={props.nameMaxLength}
        ref={props.ref}
      />

      <DirectoryBrowserDialog
        open={browserOpen()}
        onOpenChange={(open) => {
          if (!open) finishChoice(null);
        }}
        onSelect={finishChoice}
      />
    </Show>
  );
}
