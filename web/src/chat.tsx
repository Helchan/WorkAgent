import {useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent} from "react";
import {Icon, InputField, localTime, Modal} from "./controls";
import type {ResizeHandle} from "./panels";
import type {Approval, Popover, PopoverName, Request, Session, Snapshot, Values} from "./types";

function ApprovalCard({item, submit}: {item: Approval; submit: Request}) {
  const [changes, setChanges] = useState<Values>({});
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const decide = async (approved: boolean) => {
    setSubmitting(true);
    if (!await submit("approvals/" + item.id, {approved, changes, confirmed})) setSubmitting(false);
  };
  return <section className="hitl-card" aria-label="审批请求">
    <header className="hitl-title">
      <span>⚠️ {item.risk === "destructive" ? "高危审批" : "等待审批"} · {item.tool}</span>
      {!!Object.keys(item.fields).length && <span>行内可编辑</span>}
    </header>
    {item.actor && <p className="approval-actor">执行身份 {item.actor}</p>}
    <div className="hitl-form">
      {Object.entries(item.args).map(([name, value]) => item.fields[name]
        ? <InputField key={name} name={name} spec={item.fields[name]} value={changes[name] ?? value}
            multiline={(item.fields[name].maxLength ?? 0) > 150}
            onChange={(next) => setChanges((previous) => ({...previous, [name]: next}))}/>
        : <div key={name}><span>{name}</span> {String(value)}</div>)}
      {item.risk === "destructive" && <label className="check"><input type="checkbox"
        checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)}/>再次确认执行</label>}
    </div>
    <div className="hitl-btns">
      <button className="btn-cancel" onClick={() => void decide(false)} disabled={submitting}>拒绝</button>
      <button className="btn-confirm" onClick={() => void decide(true)} disabled={submitting || (item.risk === "destructive" && !confirmed)}>
        批准执行
      </button>
    </div>
  </section>;
}

type SessionEdit = {operation: "rename" | "clear" | "delete" | "delete_all"; session?: Session};

function History({active, sessions, busy, close, open, edit}: {
  active?: string; sessions: Session[]; busy: boolean; close: () => void;
  open: (id: string) => void; edit: (value: SessionEdit) => void;
}) {
  const [query, setQuery] = useState("");
  const [rowMenu, setRowMenu] = useState<{id: string; left: number; top: number} | null>(null);
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  const todayKey = localTime(today.toISOString()).slice(0, 10);
  const yesterdayKey = localTime(yesterday.toISOString()).slice(0, 10);
  const items = sessions.filter(({title}) => title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  useEffect(() => {
    if (!rowMenu) return;
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Element && !event.target.closest(".hp-more, .session-row-menu")) setRowMenu(null);
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [rowMenu]);

  const showRowMenu = (id: string, x: number, y: number) => setRowMenu({
    id, left: Math.max(6, Math.min(x, window.innerWidth - 142)),
    top: Math.max(6, Math.min(y, window.innerHeight - 105)),
  });

  return <section className="hist-pop open" aria-label="历史会话" data-popover>
    <div className="hp-head">
      <span>🕘 历史会话 <span className="hp-count">{sessions.length}</span></span>
      <button className="icon-btn" aria-label="关闭历史会话" onClick={close}><Icon name="close" size={12}/></button>
    </div>
    <div className="hp-search-wrap">
      <input className="hp-search" autoFocus aria-label="搜索会话标题" placeholder="搜索会话标题..."
        value={query} onChange={(event) => { setQuery(event.target.value); setRowMenu(null); }}/>
    </div>
    <div className="hp-list">
      {["今天", "昨天", "更早"].map((group) => {
        const bucket = items.filter(({updated}) => {
          const day = localTime(updated).slice(0, 10);
          return group === (day === todayKey ? "今天" : day === yesterdayKey ? "昨天" : "更早");
        });
        return bucket.length ? <div key={group}>
          <div className="hp-group">{group}</div>
          {bucket.map((session) => <div className={`hp-item${session.id === active ? " active" : ""}`} key={session.id}
            onContextMenu={(event) => { event.preventDefault(); showRowMenu(session.id, event.clientX, event.clientY); }}>
            <button className="hp-main session-select" disabled={busy} onClick={() => open(session.id)}>
              <div className="hp-title">{session.title}</div>
              <div className="hp-time">{localTime(session.updated)}</div>
            </button>
            <button className="hp-more" aria-label={"管理会话 " + session.title} aria-expanded={rowMenu?.id === session.id}
              onClick={(event) => {
                const rect = event.currentTarget.getBoundingClientRect();
                if (rowMenu?.id === session.id) setRowMenu(null);
                else showRowMenu(session.id, rect.right - 132, rect.bottom);
              }}>⋯</button>
            {rowMenu?.id === session.id && <div className="pop-menu open session-row-menu"
              style={{left: rowMenu.left, top: rowMenu.top}}>
              <button onClick={() => edit({operation: "rename", session})}>重命名</button>
              <button disabled={busy && active === session.id} onClick={() => edit({operation: "clear", session})}>清空消息</button>
              <div className="sep"/>
              <button className="danger" disabled={busy && active === session.id}
                onClick={() => edit({operation: "delete", session})}>删除会话</button>
            </div>}
          </div>)}
        </div> : null;
      })}
      {!items.length && <div className="hp-none">{query ? "未找到匹配的会话" : "暂无历史会话"}</div>}
    </div>
    <div className="hp-foot">
      <span className="hp-hint">右键会话可快速操作</span>
      <button className="hp-clear" disabled={busy || !sessions.length} onClick={() => edit({operation: "delete_all"})}>清空全部会话</button>
    </div>
  </section>;
}

function EditSession({edit, close, submit, error}: {edit: SessionEdit; close: () => void; submit: Request; error: string}) {
  const [title, setTitle] = useState(edit.session?.title ?? "");
  const [saving, setSaving] = useState(false);
  const rename = edit.operation === "rename";
  const heading = {rename: "重命名会话", clear: "清空会话消息", delete: "删除会话", delete_all: "清空全部会话"}[edit.operation];
  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    if (await submit("session/edit", {operation: edit.operation, id: edit.session?.id, title, confirmed: true})) close();
    else setSaving(false);
  }
  return <Modal title={heading} close={close}>
    <form onSubmit={(event) => void save(event)}>
      {rename ? <label className="session-rename">会话标题
        <input autoFocus className="hp-search" value={title} maxLength={80} required onChange={(event) => setTitle(event.target.value)}/>
      </label> : <p>{edit.session ? `将${edit.operation === "clear" ? "清空" : "删除"}「${edit.session.title}」的消息。此操作无法撤销。`
        : "将删除全部会话及其中的消息。此操作无法撤销。"}</p>}
      {error && <p className="workspace-error" role="alert">{error}</p>}
      <div className="hitl-btns">
        <button className="btn-cancel" type="button" autoFocus={!rename} onClick={close}>取消</button>
        <button className={rename ? "btn-send" : "btn-danger"} disabled={saving || (rename && !title.trim())}>
          {rename ? "保存" : "确认"}
        </button>
      </div>
    </form>
  </Modal>;
}

export function Chat({state, connected, popover, setPopover, request, error, resize, focusApproval}: {
  state: Snapshot | null; connected: boolean; popover: Popover; setPopover: (name: PopoverName | null) => void;
  request: Request; error: string; resize: ResizeHandle; focusApproval: number;
}) {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [edit, setEdit] = useState<SessionEdit | null>(null);
  const [prompt, setPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [switching, setSwitching] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const input = useRef<HTMLTextAreaElement>(null);
  const running = Boolean(state?.run_id);
  const busy = running || Boolean(state?.approvals.length) || sending || switching;
  const current = state?.session;
  const currentId = current?.id;
  const count = current?.count ?? 0;
  const approvals = state?.approvals.length ?? 0;

  useLayoutEffect(() => {
    atEnd.current = true;
    setPrompt("");
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [currentId]);

  useLayoutEffect(() => {
    if (scroll.current && atEnd.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [count, approvals, state?.draft]);

  useEffect(() => {
    if (focusApproval > 0) scroll.current?.querySelector(".hitl-card")?.scrollIntoView({block: "nearest"});
  }, [focusApproval]);

  useEffect(() => {
    if (current) setSessions((previous) => previous.map((entry) => entry.id === current.id ? current : entry));
  }, [current?.id, current?.title, current?.count, current?.updated]);

  async function send(value: string) {
    if (!connected || busy || !value.trim()) return;
    setSending(true);
    setPopover(null);
    if (await request("chat", {prompt: value.trim()})) {
      setPrompt((previous) => previous === value ? "" : previous);
      atEnd.current = true;
      if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
    }
    setSending(false);
  }

  async function open(id: string | null) {
    if (busy) return;
    setPopover(null);
    if (id === currentId) return;
    setSwitching(true);
    if (await request("session", {id})) input.current?.focus();
    setSwitching(false);
  }

  async function toggleHistory() {
    if (popover === "history") {
      setPopover(null);
      return;
    }
    setPopover("history");
    await request<{sessions: Session[]}>("sessions", {}, (response) => setSessions(response.sessions));
  }

  function handleInputKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (running) void request("stop");
      else void send(prompt);
    } else if (event.key === "/" && !prompt && connected) {
      event.preventDefault();
      setPopover(popover === "commands" ? null : "commands");
    }
  }

  return <aside className="panel ai-panel" aria-label="AI 面板">
    <header className="ai-panel-header">
      <div className="conv-head"><div className="conv-title-wrap">
        <div className="conv-title" title={current?.title}>{current?.title ?? "新会话"}</div>
        <div className="conv-meta">{current ? `${localTime(current.updated)} · ${count} 条消息` : "正在连接工作台…"}</div>
      </div></div>
      <div className="conv-actions">
        <button className="icon-btn" aria-label="新建会话" title="新建会话" disabled={!connected || busy} onClick={() => void open(null)}><Icon name="plus" size={16}/></button>
        <button className={`icon-btn${popover === "history" ? " on" : ""}`} data-popover
          aria-label="历史会话管理" aria-expanded={popover === "history"} title="历史会话管理" disabled={!connected}
          onClick={() => void toggleHistory()}><Icon name="history"/></button>
      </div>
    </header>
    <div className="chat-scroll" ref={scroll} onScroll={() => {
      const node = scroll.current;
      if (node) atEnd.current = node.scrollHeight - node.scrollTop - node.clientHeight < 36;
    }}>
      {!count && <div className="chat-empty">
        <span className="big">💬</span>
        <div>开始新的对话</div>
        {!!state?.catalog.scenarios.length && <div className="scenario-list">
          {state.catalog.scenarios.map((scenario) => <button className="btn-sm" type="button" key={scenario}
            disabled={!connected || busy} onClick={() => void send(scenario)}>{scenario}</button>)}
        </div>}
      </div>}
      {state?.messages.map((message, index) => {
        const user = message.role === "user";
        return <div className={user ? "msg user" : "msg agent"} key={`${currentId}-${index}`}>
          <div className="msg-meta">
            {!user && <span className="agent-avatar">WA</span>}
            <span className="msg-name">{user ? "你" : "WorkAgent"}</span>
            {message.created && <><span className="msg-sep">·</span><time className="msg-time" dateTime={message.created}>{localTime(message.created)}</time></>}
          </div>
          <div className="bubble">{message.text}</div>
        </div>;
      })}
      {state?.draft && <div className="msg agent">
        <div className="msg-meta"><span className="agent-avatar">WA</span><span className="msg-name">WorkAgent</span></div>
        <div className="bubble">{state.draft}</div>
      </div>}
      {state?.approvals.map((item) => <ApprovalCard key={item.id} item={item} submit={request}/>)}
    </div>
    {popover === "history" && <History active={currentId} sessions={sessions} busy={busy} open={(id) => void open(id)}
      close={() => setPopover(null)} edit={(value) => { setPopover(null); setEdit(value); }}/>}
    {edit && <EditSession edit={edit} close={() => setEdit(null)} submit={request} error={error}/>}
    {error && !edit && <p className="workspace-error" role="alert">{error}</p>}
    <form className="composer" aria-label="对话输入" onSubmit={(event) => { event.preventDefault(); void send(prompt); }}>
      <div className="composer-box">
        {resize("composer", "调整输入区高度")}
        <textarea ref={input} value={prompt} rows={1} maxLength={4000} aria-label="对话内容"
          placeholder="向 AI 发送指令（Enter 发送 / Shift+Enter 换行）..."
          onChange={(event) => setPrompt(event.target.value)} onKeyDown={handleInputKey}/>
        <div className="composer-tools">
          <button className="icon-btn command-button" type="button" data-popover aria-expanded={popover === "commands"}
            aria-label="命令与快捷指令" title="命令与快捷指令" disabled={!connected}
            onClick={() => setPopover(popover === "commands" ? null : "commands")}><Icon name="plus" size={16}/></button>
          {popover === "commands" && <div className="cmd-menu open" data-popover>
            {!!state?.catalog.commands.length && <div className="cmd-grp">命令</div>}
            {state?.catalog.commands.map((command) => <button className="cmd-item" type="button" key={command.id}
              onClick={() => { setPopover(null); void request("commands", {id: command.id}); }}>
              <span className="cmd-ico">⌘</span><span className="cmd-title">{command.title}</span>
            </button>)}
            {!!state?.catalog.scenarios.length && <div className="cmd-grp">快捷指令</div>}
            {state?.catalog.scenarios.map((scenario) => <button className="cmd-item" type="button" key={scenario}
              disabled={busy} onClick={() => void send(scenario)}>
              <span className="cmd-ico">⚡</span><span className="cmd-title">{scenario}</span>
            </button>)}
            {!state?.catalog.commands.length && !state?.catalog.scenarios.length && <div className="cmd-grp">暂无命令</div>}
          </div>}
          {state?.catalog.engine && <span className="model-select current-engine"><span className="model-name">{state.catalog.engine}</span></span>}
          {running ? <button className="action-icon-btn stopping" type="button" aria-label="停止" title="停止"
            onClick={() => void request("stop")}><Icon name="stop"/></button>
            : <button className="action-icon-btn" type="submit" disabled={!connected || busy || !prompt.trim()}
              aria-label="发送" title="发送"><Icon name="send"/></button>}
        </div>
      </div>
    </form>
  </aside>;
}
