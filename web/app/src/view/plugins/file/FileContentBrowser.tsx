import {Show, createEffect, createSignal, onCleanup} from "solid-js";
import type {FileBrowserEntry, FileContent} from "@loong/web-api";

import {useLocaleContext} from "../../../context/LocaleContext";
import {useServerContext} from "../../../context/ServerContext";
import {FileContentPreview} from "./FileContentPreview";
import {ImagePreview, isImageSuffix} from "./ImagePreview";
import {toErrorMessage} from "../../../runtime/http/http-client";

export interface FileContentBrowserProps {
  file: FileBrowserEntry;
}

/** 单个文件内容浏览页。 */
export function FileContentBrowser(props: FileContentBrowserProps) {
  const {t} = useLocaleContext();
  const {serverApiClient} = useServerContext();
  const [content, setContent] = createSignal<FileContent | null>(null);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal("");
  const [copied, setCopied] = createSignal(false);
  let loadToken = 0;
  let copyTimer: ReturnType<typeof setTimeout> | undefined;
  const isImage = () => isImageSuffix(props.file.path.slice(props.file.path.lastIndexOf(".")));

  const loadFile = async (file: FileBrowserEntry) => {
    const token = ++loadToken;
    setLoading(true);
    setError("");
    setContent(null);
    try {
      const result = await serverApiClient.files.readFile({
        path: file.path,
        max_bytes: isImage() ? 10_000_000 : undefined,
      });
      if (token !== loadToken) return;
      setContent(result);
    } catch (reason) {
      if (token !== loadToken) return;
      setError(toErrorMessage(reason));
    } finally {
      if (token === loadToken) setLoading(false);
    }
  };

  createEffect(
    () => props.file,
    (file) => {
      void loadFile(file);
    },
  );

  const copyFile = async () => {
    const value = content()?.content;
    if (value === undefined) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = value;
        textarea.className = "fixed opacity-0";
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        textarea.remove();
      }
      setCopied(true);
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  onCleanup(() => clearTimeout(copyTimer));

  return (
    <div class="relative flex min-h-0 flex-1 flex-col">
      <div class="absolute right-2 top-2 z-10 flex items-center gap-0.5">
        <Show when={!isImage()}>
          <button
            type="button"
            onClick={() => void copyFile()}
            disabled={!content() || loading()}
            class="rounded px-1.5 py-1 text-[11px] text-slate-500 outline-none transition hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:opacity-50 dark:text-slate-400 dark:hover:text-slate-200"
          >
            {copied() ? t("files.page.copied", "已复制") : t("files.page.copy", "复制")}
          </button>
        </Show>
        <button
          type="button"
          onClick={() => void loadFile(props.file)}
          disabled={loading()}
          aria-label={t("files.page.refresh", "刷新文件")}
          title={t("files.page.refresh", "刷新文件")}
          class="rounded px-1.5 py-1 text-[11px] text-slate-500 outline-none transition hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-indigo-500/40 disabled:opacity-50 dark:text-slate-400 dark:hover:text-slate-200"
        >
          {loading() ? "…" : t("files.page.refresh", "刷新")}
        </button>
      </div>

      <div class="min-h-0 flex-1 overflow-auto">
        <Show when={loading()}>
          <p class="m-0 px-2 py-2 text-[12px] text-slate-400 dark:text-slate-500">
            {t("files.page.fileLoading", "加载文件…")}
          </p>
        </Show>
        <Show when={error()}>
          <p role="alert" class="m-0 px-2 py-2 text-[12px] text-red-600 dark:text-red-400">
            {error()}
          </p>
        </Show>
        <Show when={content()}>
          {(value) => isImage()
            ? (
              <ImagePreview
                content={value().content}
                suffix={value().suffix || props.file.path.slice(props.file.path.lastIndexOf("."))}
                name={props.file.name}
                truncated={value().truncated}
              />
            )
            : (
              <FileContentPreview
                content={value().content}
                language={value().language}
              />
            )}
        </Show>
      </div>
    </div>
  );
}
