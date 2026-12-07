import {useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode} from "react";
import {Icon, localTime} from "./controls";
import type {Log, Popover, PopoverName} from "./types";

type Sizes = {left?: number; log: number; composer: number; logsCollapsed: boolean; aiCollapsed: boolean};
type Split = "left" | "log" | "composer";
const key = "workagent.layout";
const defaults: Sizes = {log: 165, composer: 84, logsCollapsed: false, aiCollapsed: false};

function readSizes(): Sizes {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "{}");
    return {
      left: Number.isFinite(saved.left) ? saved.left : undefined,
      log: Number.isFinite(saved.log) ? saved.log : defaults.log,
      composer: Number.isFinite(saved.composer) ? saved.composer : defaults.composer,
      logsCollapsed: saved.logsCollapsed === true,
      aiCollapsed: saved.aiCollapsed === true,
    };
  } catch {
    return defaults;
  }
}

export type ResizeHandle = (split: Split, label: string) => ReactNode;

export function Panels({toolbar, canvas, status, logs, chat, revealChat}: {
  toolbar: ReactNode; canvas: ReactNode; status: ReactNode; logs: ReactNode;
  chat: (resize: ResizeHandle) => ReactNode;
  revealChat: number;
}) {
  const [sizes, setSizes] = useState(readSizes);
  const root = useRef<HTMLDivElement>(null);
  const drag = useRef<{split: Split; origin: number; size: number} | null>(null);
  const [dragging, setDragging] = useState<Split | null>(null);

  useEffect(() => {
    if (revealChat) setSizes((current) => current.aiCollapsed ? {...current, aiCollapsed: false} : current);
  }, [revealChat]);

  useEffect(() => {
    if (!dragging) {
      try { localStorage.setItem(key, JSON.stringify(sizes)); } catch { /* Storage can be disabled. */ }
    }
  }, [sizes, dragging]);

  const measure = (split: Split) => {
    const selector = {left: ".left-column", log: ".log-panel", composer: ".composer"}[split];
    const bounds = root.current?.querySelector(selector)?.getBoundingClientRect();
    return (split === "left" ? bounds?.width : bounds?.height) ?? 0;
  };

  const startDrag = (event: PointerEvent<HTMLDivElement>, split: Split) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = {split, origin: split === "left" ? event.clientX : event.clientY, size: measure(split)};
    setDragging(split);
  };

  const moveDrag = (event: PointerEvent<HTMLDivElement>) => {
    const moving = drag.current;
    if (!moving) return;
    const delta = moving.split === "left" ? event.clientX - moving.origin : moving.origin - event.clientY;
    setSizes((current) => ({...current, [moving.split]: Math.max(0, Math.round(moving.size + delta))}));
  };

  const endDrag = () => {
    const moving = drag.current;
    if (!moving) return;
    const visible = Math.round(measure(moving.split));
    setSizes((current) => ({...current, [moving.split]: visible}));
    drag.current = null;
    setDragging(null);
  };

  function resizeKey(event: KeyboardEvent, split: Split) {
    const keys = split === "left" ? ["ArrowLeft", "ArrowRight"] : ["ArrowDown", "ArrowUp"];
    const direction = keys.indexOf(event.key);
    if (direction < 0) return;
    event.preventDefault();
    setSizes((current) => ({...current, [split]: measure(split) + (direction === 0 ? -16 : 16)}));
  }

  const resize: ResizeHandle = (split, label) => <div role="separator" tabIndex={0} aria-label={label}
    aria-orientation={split === "left" ? "vertical" : "horizontal"}
    className={`sz ${split === "left" ? "sz-v" : "sz-h"} sz-${split}${dragging === split ? " dragging" : ""}`}
    onPointerDown={(event) => startDrag(event, split)} onPointerMove={moveDrag}
    onLostPointerCapture={endDrag} onKeyDown={(event) => resizeKey(event, split)}/>;

  const layout = {
    "--left-w": sizes.left === undefined ? "66%" : sizes.left + "px",
    "--wanted-log": sizes.log + "px",
    "--wanted-composer": sizes.composer + "px",
  } as CSSProperties;

  return <div className={`app-shell${dragging ? " resizing resizing-" + dragging : ""}`} style={layout} ref={root}>
    <main className={`workspace${sizes.aiCollapsed ? " ai-collapsed" : ""}`}>
      <div className={`left-column${sizes.logsCollapsed ? " logs-collapsed" : ""}`}>
        {toolbar}
        <div className="canvas-frame">
          {canvas}
          {!sizes.logsCollapsed && resize("log", "调整日志高度")}
          <button className="panel-toggle log-toggle" type="button"
            aria-label={sizes.logsCollapsed ? "展开日志" : "折叠日志"}
            title={sizes.logsCollapsed ? "展开日志" : "折叠日志"}
            aria-expanded={!sizes.logsCollapsed}
            onClick={() => setSizes((current) => ({...current, logsCollapsed: !current.logsCollapsed}))}>
            <Icon name={sizes.logsCollapsed ? "up" : "down"}/>
          </button>
        </div>
        <div className="log-frame" hidden={sizes.logsCollapsed}>{logs}</div>
        {status}
      </div>
      {!sizes.aiCollapsed && <>
        {chat(resize)}
        {resize("left", "调整工作区宽度")}
      </>}
      <button className="panel-toggle ai-toggle" type="button"
        aria-label={sizes.aiCollapsed ? "展开 AI 面板" : "折叠 AI 面板"}
        title={sizes.aiCollapsed ? "展开 AI 面板" : "折叠 AI 面板"}
        aria-expanded={!sizes.aiCollapsed}
        onClick={() => setSizes((current) => ({...current, aiCollapsed: !current.aiCollapsed}))}>
        <Icon name={sizes.aiCollapsed ? "left" : "right"}/>
      </button>
    </main>
  </div>;
}

export function Logs({entries, popover, setPopover, clear, showError}: {
  entries: Log[]; popover: Popover; setPopover: (name: PopoverName | null) => void;
  clear: () => Promise<boolean>; showError: (message: string) => void;
}) {
  const [search, setSearch] = useState(false);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const [position, setPosition] = useState({left: 0, top: 0});
  const body = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const selected = useRef("");
  const newest = entries.at(-1)?.id;
  const text = (entry: Log) => `[${localTime(entry.time).slice(11)}] ${entry.text}`;
  const pattern = query ? new RegExp("(" + query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi") : null;
  let found = 0;
  const lines = entries.map((entry) => {
    const parts = pattern ? text(entry).split(pattern) : [text(entry)];
    const offset = found;
    found += (parts.length - 1) / 2;
    return {entry, parts, offset};
  });
  const active = found ? index % found : -1;

  useEffect(() => {
    if (search) searchInput.current?.focus();
  }, [search]);

  useEffect(() => {
    if (search && active >= 0) body.current?.querySelector(".log-hit.active")?.scrollIntoView({block: "nearest"});
    else if (!search && body.current) body.current.scrollTop = body.current.scrollHeight;
  }, [active, search, newest, query]);

  function jump(direction: number) {
    if (found) setIndex((active + direction + found) % found);
  }

  function closeSearch() {
    setSearch(false);
    setQuery("");
    setIndex(0);
  }

  async function copy(value: string) {
    setPopover(null);
    if (!value) return;
    try {
      if (navigator.clipboard) await navigator.clipboard.writeText(value);
      else throw new Error("Clipboard API unavailable");
    } catch {
      const field = document.createElement("textarea");
      field.className = "clipboard-fallback";
      field.value = value;
      document.body.append(field);
      field.select();
      const copied = document.execCommand("copy");
      field.remove();
      if (!copied) showError("无法复制日志");
    }
  }

  return <section className="panel log-panel" aria-label="运行日志" tabIndex={0}
    onContextMenu={(event) => {
      event.preventDefault();
      selected.current = window.getSelection()?.toString() ?? "";
      setPosition({left: Math.max(0, Math.min(event.clientX, window.innerWidth - 146)),
        top: Math.max(0, Math.min(event.clientY, window.innerHeight - 120))});
      setPopover("log");
    }}
    onKeyDown={(event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "f") {
        event.preventDefault();
        setSearch(true);
        searchInput.current?.focus();
      } else if (event.key === "Escape" && search) closeSearch();
    }}>
    {search && <div className="log-search open">
      <input ref={searchInput} aria-label="搜索日志" placeholder="搜索日志，Enter 跳下一个..."
        value={query} onChange={(event) => { setIndex(0); setQuery(event.target.value); }}
        onKeyDown={(event) => {
          if (["ArrowUp", "ArrowDown", "Enter"].includes(event.key)) {
            event.preventDefault();
            jump(event.key === "ArrowUp" || event.shiftKey ? -1 : 1);
          }
        }}/>
      <span className="log-search-count" aria-live="polite">{active + 1}/{found}</span>
      <button className="log-search-nav" aria-label="上一个匹配" disabled={!found} onClick={() => jump(-1)}><Icon name="up"/></button>
      <button className="log-search-nav" aria-label="下一个匹配" disabled={!found} onClick={() => jump(1)}><Icon name="down"/></button>
      <button className="log-search-close" aria-label="关闭搜索" onClick={closeSearch}><Icon name="close" size={10}/></button>
    </div>}
    <div className="log-body" ref={body}>
      {lines.map(({entry, parts, offset}) => <div className={`log-line log-${entry.level}`} key={entry.id}>
        {parts.map((part, i) => i % 2 === 0 ? part : <mark key={i}
          className={`log-hit${active === offset + (i - 1) / 2 ? " active" : ""}`}>{part}</mark>)}
      </div>)}
      {!entries.length && <div className="log-empty">等待操作</div>}
    </div>
    {popover === "log" && <div className="pop-menu open" data-popover style={position}>
      <button disabled={!selected.current} onClick={() => void copy(selected.current)}>复制选中</button>
      <button disabled={!entries.length} onClick={() => void copy(entries.map(text).join("\n"))}>复制全部</button>
      <button onClick={() => { setPopover(null); setSearch(true); }}>搜索日志</button>
      <div className="sep"/>
      <button className="danger" disabled={!entries.length} onClick={() => { setPopover(null); void clear(); }}>清空日志</button>
    </div>}
  </section>;
}
