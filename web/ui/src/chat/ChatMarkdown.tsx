import {For, Show, createMemo, createSignal, onCleanup} from "solid-js";
import {codeToHtml, type Lang} from "@pierre/highlights";
import githubDark from "@pierre/highlights/themes/github-dark";
import {Marked, Renderer, type Token, type Tokens, type TokenizerAndRendererExtension} from "marked";
import markedKatex from "marked-katex-extension";
import "katex/dist/katex.min.css";

import {CheckIcon, CopyIcon} from "../assets/icons";
import {useUiI18n} from "../i18n";
import {copyText} from "./copy";

export interface ChatMarkdownProps {
  content: string;
  /** 点击消息中的 <file path="..."> 时打开文件。 */
  onFileOpen?: (path: string) => void;
}

interface CodePart {
  language: string;
  text: string;
}

type MarkdownPart =
  | {type: "html"; html: string}
  | {type: "code"; code: CodePart};

const CODE_PLACEHOLDER = /<!--CODE_BLOCK_(\d+)-->/g;

function highlightCode(text: string, language: string): string {
  if (!language) return "";
  try {
    const html = new TextDecoder().decode(codeToHtml(text, {
      lang: language as Lang,
      theme: githubDark,
    }));
    const start = html.indexOf("<code>");
    const end = html.lastIndexOf("</code>");
    return start === -1 || end === -1 ? "" : html.slice(start + 6, end);
  } catch {
    return "";
  }
}

function CodeBlock(props: CodePart) {
  const {t} = useUiI18n();
  const [copied, setCopied] = createSignal(false);
  const highlighted = createMemo(() => highlightCode(props.text, props.language));
  let timer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (timer) clearTimeout(timer);
  });

  const copy = async () => {
    if (!await copyText(props.text)) return;
    setCopied(true);
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div class="overflow-hidden rounded-md border my-[10px] border-slate-700 bg-slate-800">
      <div class="flex h-8 items-center justify-between border-b border-slate-600 bg-slate-700 px-2.5 text-[11px] text-slate-300">
        <span class="min-w-0 truncate">{props.language || "text"}</span>
        <button
          type="button"
          onClick={copy}
          aria-label={copied() ? t("chat.copied", "已复制") : t("chat.copyCode", "复制代码")}
          title={copied() ? t("chat.copied", "已复制") : t("chat.copyCode", "复制代码")}
          class="grid h-6 w-6 shrink-0 place-items-center rounded text-slate-400 outline-none transition hover:bg-slate-600 hover:text-white focus-visible:ring-2 focus-visible:ring-indigo-400/40"
        >
          {copied()
            ? <CheckIcon class="h-3.5 w-3.5 text-emerald-400" />
            : <CopyIcon class="h-3.5 w-3.5" />}
        </button>
      </div>
      <pre class="m-0 overflow-x-auto p-3 text-[12px] leading-5 text-slate-100">
        <Show
          when={highlighted()}
          fallback={(
            <code class="font-mono text-slate-100 whitespace-pre">
              {props.text}
            </code>
          )}
        >
          <code class="font-mono" innerHTML={highlighted()} />
        </Show>
      </pre>
    </div>
  );
}

interface FileTagToken extends Tokens.Generic {
  type: "fileTag";
  raw: string;
  path: string;
  text: string;
  tokens: Token[];
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fileBaseName(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

/** 将 <file path="...">label</file> 解析为可点击文件标签。 */
function fileTagExtension(enabled: boolean): TokenizerAndRendererExtension {
  return {
    name: "fileTag",
    level: "inline",
    start(src: string) {
      const index = src.search(/<file\b/i);
      return index < 0 ? undefined : index;
    },
    tokenizer(src: string) {
      const match = /^<file\b([^>]*)>([\s\S]*?)<\/file>/i.exec(src);
      if (!match) return undefined;
      const pathMatch = /\bpath\s*=\s*(["'])(.*?)\1/i.exec(match[1]);
      if (!pathMatch || !pathMatch[2].trim()) return undefined;
      return {
        type: "fileTag",
        raw: match[0],
        path: pathMatch[2].trim(),
        text: match[2],
        tokens: this.lexer.inlineTokens(match[2]),
      } satisfies FileTagToken;
    },
    renderer(token: Tokens.Generic) {
      const file = token as FileTagToken;
      const label = file.tokens.length > 0
        ? this.parser.parseInline(file.tokens)
        : escapeHtml(fileBaseName(file.path));
      const content = `<span class="min-w-0 truncate">${label}</span>`;
      if (!enabled) {
        return `<span class="inline-flex max-w-full items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">${content}</span>`;
      }
      return `<button type="button" data-chat-file-path="${escapeHtml(file.path)}" title="${escapeHtml(file.path)}" class="inline-flex max-w-full items-center gap-1 rounded bg-indigo-50 px-1.5 py-0.5 text-[12px] font-medium text-indigo-600 underline underline-offset-2 outline-none transition hover:bg-indigo-100 focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:bg-indigo-500/10 dark:text-indigo-300 dark:hover:bg-indigo-500/20">${content}</button>`;
    },
  };
}

/** Markdown 渲染：默认使用 marked，代码块使用自定义高亮与复制。 *//** Markdown 渲染：默认使用 marked，代码块使用自定义高亮与复制。 */
export function ChatMarkdown(props: ChatMarkdownProps) {
  const parts = createMemo<MarkdownPart[]>(() => {
    const codes: CodePart[] = [];
    const renderer = new Renderer();
    renderer.code = ({text, lang}) => {
      const index = codes.push({language: lang ?? "", text}) - 1;
      return `<!--CODE_BLOCK_${index}-->`;
    };

    const parser = new Marked();
    parser.use(
      {extensions: [fileTagExtension(Boolean(props.onFileOpen))]},
      markedKatex({
        throwOnError: false,
        nonStandard: true,
      }),
    );
    // 文件标签经常被模型包在行内代码中；去掉包裹的反引号，交给 fileTag 扩展渲染。
    const content = props.content.replace(
      /`\s*(<file\b[^>]*>[\s\S]*?<\/file>)\s*`/gi,
      "$1",
    );
    const html = parser.parse(content, {
      async: false,
      breaks: true,
      gfm: true,
      renderer,
    }) as string;

    const result: MarkdownPart[] = [];
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    CODE_PLACEHOLDER.lastIndex = 0;
    while ((match = CODE_PLACEHOLDER.exec(html)) !== null) {
      if (match.index > lastIndex) {
        result.push({type: "html", html: html.slice(lastIndex, match.index)});
      }
      const code = codes[Number(match[1])];
      if (code) result.push({type: "code", code});
      lastIndex = match.index + match[0].length;
    }
    if (lastIndex < html.length) {
      result.push({type: "html", html: html.slice(lastIndex)});
    }
    return result;
  });

  const openFile = (event: MouseEvent) => {
    if (!props.onFileOpen) return;
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>("[data-chat-file-path]");
    const path = target?.dataset.chatFilePath;
    if (!path) return;
    event.preventDefault();
    props.onFileOpen(path);
  };

  return (
    <div onClick={openFile} class="text-[14px] leading-6 text-slate-700 dark:text-slate-200 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0 [&_a]:text-indigo-600 [&_a]:underline [&_a]:underline-offset-2 dark:[&_a]:text-indigo-300 [&_blockquote]:my-2 [&_blockquote]:border-l-2 [&_blockquote]:border-slate-300 [&_blockquote]:pl-3 [&_blockquote]:text-slate-500 dark:[&_blockquote]:border-slate-600 dark:[&_blockquote]:text-slate-400 [&_p_code]:rounded [&_p_code]:bg-slate-200/70 [&_p_code]:px-1 [&_p_code]:py-0.5 [&_p_code]:text-[12px] [&_p_code]:text-slate-700 dark:[&_p_code]:bg-slate-700 dark:[&_p_code]:text-slate-200 [&_li_code]:rounded [&_li_code]:bg-slate-200/70 [&_li_code]:px-1 [&_li_code]:py-0.5 [&_li_code]:text-[12px] [&_li_code]:text-slate-700 dark:[&_li_code]:bg-slate-700 dark:[&_li_code]:text-slate-200 [&_td_code]:rounded [&_td_code]:bg-slate-200/70 [&_td_code]:px-1 [&_td_code]:py-0.5 [&_td_code]:text-[12px] [&_td_code]:text-slate-700 dark:[&_td_code]:bg-slate-700 dark:[&_td_code]:text-slate-200 [&_h1]:mb-2 [&_h1]:mt-3 [&_h1]:text-base [&_h1]:font-semibold [&_h2]:mb-2 [&_h2]:mt-3 [&_h2]:text-sm [&_h2]:font-semibold [&_h3]:mb-2 [&_h3]:mt-3 [&_h3]:text-[13px] [&_h3]:font-semibold [&_h4]:mb-2 [&_h4]:mt-3 [&_h4]:text-[13px] [&_h4]:font-medium [&_h5]:mb-2 [&_h5]:mt-3 [&_h5]:text-[13px] [&_h5]:font-medium [&_h6]:mb-2 [&_h6]:mt-3 [&_h6]:text-[13px] [&_h6]:font-medium [&_hr]:my-3 [&_hr]:border-slate-200 dark:[&_hr]:border-slate-700 [&_li]:my-0.5 [&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-2 [&_pre]:my-2 [&_pre_code]:bg-transparent [&_pre_code]:p-0 [&_table]:my-2 [&_table]:w-full [&_table]:border-collapse [&_table]:text-left [&_table]:text-[12px] [&_td]:border-b [&_td]:border-slate-100 [&_td]:px-2 [&_td]:py-1.5 dark:[&_td]:border-slate-800 [&_th]:border-b [&_th]:border-slate-200 [&_th]:px-2 [&_th]:py-1.5 [&_th]:font-medium dark:[&_th]:border-slate-700 [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5">
      <For each={parts()}>
        {(part) => part.type === "code"
          ? <CodeBlock language={part.code.language} text={part.code.text} />
          : <div class="contents" innerHTML={part.html} />}
      </For>
    </div>
  );
}
