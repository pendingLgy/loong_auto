import {createMemo} from "solid-js";
import {codeToHtml, isSupportedLanguage, Lang} from "@pierre/highlights";
import githubDark from "@pierre/highlights/themes/github-dark-default";
import githubLight from "@pierre/highlights/themes/github-light-default";

import {useGlobalContext} from "../../../context/GlobalContext";

export interface FileContentPreviewProps {
  content: string;
  language: string;
}

const LANGUAGE_ALIASES: Record<string, string> = {
  md: "markdown",
  mdx: "mdx",
  yml: "yaml",
  sh: "shellscript",
  bash: "shellscript",
  zsh: "shellscript",
  js: "javascript",
  ts: "typescript",
};

function resolveLanguage(rawLang: string): Lang {
  const normalized = rawLang.trim().toLowerCase();
  const mapped = LANGUAGE_ALIASES[normalized] ?? normalized;
  if (mapped && isSupportedLanguage(mapped)) {
    return mapped as Lang;
  }
  return "text" as Lang;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function FileContentPreview(props: FileContentPreviewProps) {
  const {resolvedTheme} = useGlobalContext();
  const lineNumbers = createMemo(() => {
    const count = Math.max(1, props.content.split("\n").length);
    return Array.from({length: count}, (_, index) => String(index + 1)).join("\n");
  });

  const html = createMemo(() => {
    const language = resolveLanguage(props.language);
    const theme = resolvedTheme() === "dark" ? githubDark : githubLight;
    try {
      return new TextDecoder().decode(codeToHtml(props.content, {lang: language, theme}));
    } catch (err) {
      console.warn("[FileContentPreview] codeToHtml fallback:", {
        rawLanguage: props.language,
        language,
        err,
      });
      return `<pre class="highlights">${escapeHtml(props.content)}</pre>`;
    }
  });

  return (
    <div class="flex min-h-full min-w-0 overflow-auto text-[11px] leading-5">
      <pre
        aria-hidden="true"
        class="m-0 shrink-0 select-none border-r border-slate-200 bg-slate-50 py-2 pl-2 pr-2 text-right font-mono text-slate-400 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-500"
      >
        {lineNumbers()}
      </pre>
      <div
        class="min-w-0 flex-1 [&_pre]:m-0 [&_pre]:min-h-full [&_pre]:overflow-visible [&_pre]:p-2"
        innerHTML={html()}
      />
    </div>
  );
}
