import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {Chat} from "./chat";
import {Icon, InputField, Modal} from "./controls";
import {Logs, Panels} from "./panels";
import {api, saveCsv, sessionId, watch} from "./transport";
import type {Catalog, Popover, PopoverName, Request, Snapshot, Values, View} from "./types";
import "../../docs/workagent-ui.css";
import "./style.css";

function tableText(value: unknown) {
  if (value == null) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function csvField(value: unknown) {
  const field = tableText(value);
  const safe = typeof value === "string" && /^[\s\uFEFF]*[=+\-@]/.test(field) ? "'" + field : field;
  return '"' + safe.replaceAll('"', '""') + '"';
}

function Canvas({state, connected, selectView, action, request, showError}: {
  state: Snapshot | null; connected: boolean; selectView: (view: string) => Promise<void>;
  action: (id: string, args?: object) => Promise<boolean>;
  request: Request; showError: (message: string) => void;
}) {
  const widget = state?.widget;
  const selected = state?.catalog.views.find((view) => view.id === state.view);
  const canRefresh = connected && !!widget && state?.status !== "loading";
  const [changes, setChanges] = useState<Values>({});
  const applied = JSON.stringify(state?.filters);
  useEffect(() => setChanges({}), [state?.view_visit, applied]);

  async function refresh() {
    if (!state) return;
    if (Object.keys(changes).length && !await action("ui.set_filters", {filters: {...state.filters, ...changes}})) return;
    await action("ui.refresh");
  }

  async function download() {
    if (!widget || !state?.rows.length) return;
    const headers = widget.columns.map(([, title]) => csvField(title)).join(",");
    const rows = state.rows.map((row) => widget.columns.map(([column]) => csvField(row[column])).join(","));
    try {
      const name = (selected?.title ?? "WorkAgent").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "-");
      await saveCsv(name + ".csv", "\uFEFF" + [headers, ...rows].join("\r\n") + "\r\n");
    } catch (failure) {
      showError(failure instanceof Error ? failure.message : "无法导出 CSV");
    }
  }

  return <section className="panel canvas-panel" aria-label="内容呈现区">
    <header className="canvas-header">
      <div className="canvas-tabs" aria-label="工作台视图">
        {state?.catalog.views.map((view) => <button className={`ctab${selected?.id === view.id ? " active" : ""}`}
          aria-pressed={selected?.id === view.id} key={view.id} title={view.title}
          disabled={!connected} onClick={() => void selectView(view.id)}>📊 {view.title}</button>)}
        {!state?.catalog.views.length && <span className="view-badge on">📊 工作台</span>}
      </div>
      <div className="canvas-tools">
        <button className={`btn-sm${state?.pinned ? " pinned" : ""}`} aria-pressed={Boolean(state?.pinned)}
          disabled={!connected || !widget}
          onClick={() => void request("pin", {pinned: !state?.pinned})}>
          📌 {state?.pinned ? "已钉住" : "钉住视图"}
        </button>
        <button className="btn-sm" disabled={!state?.rows.length || state.status !== "ready"}
          onClick={() => void download()}>导出 CSV</button>
      </div>
    </header>
    <div className="canvas-body">
      {widget && state ? <section className="widget-card">
        <div className="widget-title">
          <span>{widget.title}</span>
          <form className="view-filters" onSubmit={(event) => { event.preventDefault(); void refresh(); }}>
            {Object.entries(selected?.filters.properties ?? {}).map(([name, spec]) => <InputField key={name}
              name={name} spec={spec} value={changes[name] ?? state.filters[name]}
              onChange={(value) => setChanges((current) => ({...current, [name]: value}))}/>)}
            <button className="btn-sm" disabled={!canRefresh}>刷新</button>
          </form>
        </div>
        <div className="table-frame">
          <table aria-label={widget.title}>
            <thead><tr>{widget.columns.map(([key, title]) => <th scope="col" key={key}>{title}</th>)}</tr></thead>
            <tbody>{state.rows.map((row, index) => <tr key={index}>
              {widget.columns.map(([key]) => <td key={key}>{key === "status" ? <span
                className={`tag ${row[key] === "待处理" ? "tag-mid" : row[key] === "已完成" ? "tag-success" : "tag-neutral"}`}>
                {tableText(row[key])}</span> : tableText(row[key])}</td>)}
            </tr>)}</tbody>
          </table>
        </div>
        {!state.rows.length && <p className="table-state" role="status">
          {state.status === "loading" ? "正在加载…" : state.status === "error" ? "刷新失败"
            : state.status === "ready" ? "暂无匹配记录" : "点击刷新查看结果"}
        </p>}
      </section> : <section className="widget-card empty-view">
        <div className="widget-title"><span>工作台</span></div>
        <p>{!state ? "正在连接工作台…" : state.catalog.views.length ? "从视图菜单打开一个视图。" : "暂无可用视图。启用提供视图的扩展后即可在这里查看。"}</p>
      </section>}
    </div>
  </section>;
}

function Settings({catalog, close}: {catalog: Catalog | undefined; close: () => void}) {
  return <Modal title="系统设置" close={close}>
    <h3>扩展设置</h3>
    {!catalog?.plugins.length && <p>尚未加载扩展。</p>}
    {catalog?.plugins.map((plugin) => {
      const config = catalog.settings[plugin.id];
      return <section className="setting" key={plugin.id}>
        <div className="setting-title"><strong>{config?.title ?? plugin.id}</strong><span>{plugin.status}</span></div>
        {plugin.detail && <p>{plugin.detail}</p>}
        {config && <dl>{Object.entries(config.fields).map(([key, field]) => <div key={key}>
          <dt>{field.title || key}</dt><dd>{String(config.values[key] ?? "未配置")}</dd>
        </div>)}</dl>}
      </section>;
    })}
    <div className="hitl-btns"><button className="btn-cancel" onClick={close}>关闭</button></div>
  </Modal>;
}

function App() {
  const [state, setState] = useState<Snapshot | null>(null);
  const [connected, setConnected] = useState(false);
  const [popover, setPopover] = useState<Popover>(null);
  const [modal, setModal] = useState<"about" | "settings" | "login" | null>(null);
  const [error, setError] = useState("");
  const [boot, setBoot] = useState(0);
  const [focusApproval, setFocusApproval] = useState(0);
  const stateRef = useRef<Snapshot | null>(null);
  const activeView = useRef(false);

  function receive(incoming: Snapshot) {
    const current = stateRef.current;
    if (current?.id === incoming.id && current.sequence > incoming.sequence) return;
    stateRef.current = incoming;
    if (current?.session_id !== incoming.session_id) sessionId(incoming.session_id);
    setState(incoming);
  }

  useEffect(() => {
    let closed = false;
    let disconnect: (() => void) | undefined;
    setConnected(false);
    async function connect() {
      const saved = stateRef.current;
      const snapshot = saved ?? await api<Snapshot>("/api/workspaces", {session_id: sessionId()});
      if (closed) return;
      receive(snapshot);
      const base = "/api/workspaces/" + snapshot.id;
      disconnect = watch<Snapshot>(base + "/events", (incoming) => {
        if (!closed) receive(incoming);
      }, (ready) => { if (!closed) setConnected(ready); });
      const view = snapshot.catalog.views[0];
      if (!saved && view) {
        await api(base + "/actions", {id: "ui.open_view", args: {view_id: view.id}});
        await api(base + "/actions", {id: "ui.refresh", args: {}});
      }
    }
    void connect().catch((failure: Error) => { if (!closed) setError(failure.message); });
    return () => {
      closed = true;
      disconnect?.();
    };
  }, [boot]);

  useEffect(() => {
    if (!popover) return;
    const onClick = (event: PointerEvent) => {
      if (event.target instanceof Element && !event.target.closest("[data-popover]")) setPopover(null);
    };
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setPopover(null);
    };
    document.addEventListener("pointerdown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [popover]);

  const toggle = (item: PopoverName) => setPopover(popover === item ? null : item);
  const openModal = (item: "about" | "settings" | "login") => {
    setPopover(null);
    setModal(item);
  };
  const request: Request = async <T,>(path: string, body = {}, callback?: (value: T) => void) => {
    const current = stateRef.current;
    if (!current) return false;
    setError("");
    try {
      const response = await api<T>("/api/workspaces/" + current.id + "/" + path, body);
      if (path === "session" || path === "session/edit") receive(response as Snapshot);
      callback?.(response);
      return true;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "请求失败");
      return false;
    }
  };
  const action = (id: string, args = {}) => request("actions", {id, args});
  const selectView = async (id: string) => {
    setPopover(null);
    if (activeView.current) return;
    activeView.current = true;
    try {
      if (await action("ui.open_view", {view_id: id})) await action("ui.refresh");
    } finally {
      activeView.current = false;
    }
  };
  const selectItem = (view: View) => <button key={view.id} className={state?.view === view.id ? "active" : ""}
    disabled={!connected} onClick={() => void selectView(view.id)}>📊 {view.title}</button>;
  const catalog = state?.catalog;
  const approvals = state?.approvals.length ?? 0;

  return <>
    <Panels revealChat={focusApproval}
      toolbar={<header className="panel menu-bar" aria-label="工作台菜单">
        <div className="menu-left">
          <nav className="menu-nav" aria-label="主菜单">
            <div className="menu-wrap" data-popover>
              <button className="m-item active view-trigger" onClick={() => toggle("view")} aria-expanded={popover === "view"}>
                视图 <Icon name="down" size={10}/>
              </button>
              {popover === "view" && <div className="view-menu open">
                <div className="vm-grp">预定义视图</div>
                {catalog?.views.map(selectItem)}
                {!catalog?.views.length && <div className="vm-grp">暂无可用视图</div>}
              </div>}
            </div>
            <button className="m-item" disabled title="记忆库尚未接入">记忆库</button>
            <button className="m-item" onClick={() => openModal("settings")}>设置</button>
            <button className="m-item" onClick={() => openModal("about")}>关于</button>
          </nav>
        </div>
        <div className="menu-actions">
          <div className="bell-wrap" data-popover>
            <button className={`bell-btn${popover === "notifications" ? " on" : ""}`} aria-label="通知中心"
              aria-expanded={popover === "notifications"} title="通知中心" onClick={() => toggle("notifications")}>
              <Icon name="bell" size={16}/>
              {approvals > 0 && <span className="bell-badge on">{approvals}</span>}
            </button>
            {popover === "notifications" && <section className="notif-pop open" aria-label="通知">
              <header className="np-head">🔔 通知中心</header>
              <div className="np-list">
                {state?.approvals.map((item) => <button className="np-item unread" key={item.id}
                  onClick={() => { setPopover(null); setFocusApproval((count) => count + 1); }}>
                  <span className="np-dot"/><span className="np-title">等待审批 · {item.tool}</span>
                </button>)}
                {!approvals && <p className="hp-none">暂无通知</p>}
              </div>
            </section>}
          </div>
          <button className="sso-btn" onClick={() => openModal("login")}>登录</button>
        </div>
      </header>}
      canvas={<Canvas state={state} connected={connected} selectView={selectView} action={action} request={request} showError={setError}/>}
      logs={<Logs entries={state?.log_entries ?? []} popover={popover} setPopover={setPopover}
        clear={() => request("logs/clear")} showError={setError}/>}
      status={<footer className="status-bar" aria-label="连接状态">
        <span className="sb-spacer"/>
        {error && <span className="status-error" title={error} role="status">{error}</span>}
        <div className="sb-right">
          <span className="sb-item" aria-label="邮箱未接入" title="邮箱未接入"><Icon name="mail" size={14}/><span className="sb-dot"/></span>
          <button className={`sb-item clickable ${connected ? "ok" : "warn"}`}
            aria-label={connected ? "本地引擎已连接" : "重新连接本地引擎"}
            title={connected ? `${catalog?.engine ?? "引擎"} · 本地已连接` : "引擎未连接 · 点击重试"}
            onClick={() => { if (!connected) { setError(""); setBoot((value) => value + 1); } }}>
            <Icon name="engine" size={14}/><span className="sb-dot"/>
          </button>
          {catalog?.version && <button className="sb-item clickable sb-ver" onClick={() => openModal("about")} title="关于 WorkAgent">
            v{catalog.version}
          </button>}
        </div>
      </footer>}
      chat={(resize) => <Chat state={state} connected={connected} popover={popover} setPopover={setPopover}
        request={request} error={error} resize={resize} focusApproval={focusApproval}/>}
    />
    {modal === "settings" && <Settings catalog={catalog} close={() => setModal(null)}/>}
    {modal === "login" && <Modal title="登录" close={() => setModal(null)}>
      <p>当前使用本地{catalog?.engine ?? "引擎"}。接入 SSO 扩展后即可登录。</p>
      <div className="hitl-btns"><button className="btn-cancel" onClick={() => setModal(null)}>关闭</button></div>
    </Modal>}
    {modal === "about" && <Modal title="WorkAgent" close={() => setModal(null)}>
      <p>本地工作流工作台</p>
      {catalog?.version && <p>版本 v{catalog.version}</p>}
      <div className="hitl-btns"><button className="btn-cancel" onClick={() => setModal(null)}>关闭</button></div>
    </Modal>}
  </>;
}

createRoot(document.getElementById("root")!).render(<App/>);
