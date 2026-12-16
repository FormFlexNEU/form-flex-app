"use client";

/**
 * PT Copilot chat panel (COPILOT_SPEC 11).
 *
 * Privacy: the AI only ever sees pseudonymous tokens (PAT-XXXX). @mentions insert a token before
 * sending; answers come back with tokens and are swapped for names here, using the PT's own
 * roster (/copilot/roster). Names never go to the model.
 */
import { Fragment, KeyboardEvent, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/lib/auth";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TOKEN_RE = /\bPAT-[A-Z0-9]{4}\b/g;
const DRAFT_LABEL = "Draft for PT review";
const FAULT_NAMES: Record<string, string> = {
  upper_arm_swing: "elbow moving",
  body_lean: "leaning",
  too_fast: "too fast",
  incomplete_rom: "not curling all the way up",
  incomplete_extension: "not lowering fully",
};
const FAULT_RE = new RegExp(`\`?\\b(${Object.keys(FAULT_NAMES).join("|")})\\b\`?`, "g");

type RosterToken = { token: string; patient_id: string; name: string };
type Thread = { id: string; created_at: string; preview: string };
type Msg = { role: "user" | "assistant" | "error"; text: string };

const SUGGESTIONS = [
  "Draft a short progress note for @",
  "Give me a two-minute brief on @",
  "Which of my patients got worse recently, and why?",
  "Is @'s form worse late in the set?",
];

export function Copilot() {
  const { getToken } = useAuth();
  const [open, setOpen] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [roster, setRoster] = useState<RosterToken[]>([]);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lastQuestion, setLastQuestion] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [mention, setMention] = useState<{ query: string; start: number; index: number } | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const call = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const token = await getToken();
      return fetch(`${API}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...init.headers,
        },
      });
    },
    [getToken],
  );

  const loadThreads = useCallback(async () => {
    const r = await call("/copilot/threads");
    if (r.ok) setThreads(await r.json());
  }, [call]);

  useEffect(() => {
    void (async () => {
      try {
        const r = await call("/copilot/roster");
        if (r.status === 404) return setEnabled(false);
        if (r.ok) setRoster(await r.json());
      } catch {
        /* backend down: button still shows; errors surface on send */
      }
    })();
  }, [call]);

  useEffect(() => {
    if (open) {
      void loadThreads();
      inputRef.current?.focus();
    }
  }, [open, loadThreads]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, status]);

  const nameFor = useMemo(() => new Map(roster.map((r) => [r.token, r.name])), [roster]);
  const deTokenize = useCallback(
    (text: string) =>
      text
        .replace(TOKEN_RE, (t) => nameFor.get(t) ?? "a patient")
        .replace(FAULT_RE, (_m, f: string) => FAULT_NAMES[f]),
    [nameFor],
  );

  // @Name in the input -> token before sending (longest names first)
  const tokenize = useCallback(
    (text: string) =>
      [...roster]
        .sort((a, b) => b.name.length - a.name.length)
        .reduce((t, r) => t.split(`@${r.name}`).join(r.token), text),
    [roster],
  );

  const matches = useMemo(() => {
    if (!mention) return [];
    const q = mention.query.toLowerCase();
    return roster.filter((r) => r.name.toLowerCase().includes(q)).slice(0, 6);
  }, [mention, roster]);

  function onInput(value: string, caret: number) {
    setInput(value);
    const before = value.slice(0, caret);
    const m = /@([\w ]{0,30})$/.exec(before);
    if (m && !/ {2}$/.test(m[1])) setMention({ query: m[1], start: caret - m[0].length, index: 0 });
    else setMention(null);
  }

  function pickMention(r: RosterToken) {
    if (!mention) return;
    const caret = inputRef.current?.selectionStart ?? input.length;
    const next = `${input.slice(0, mention.start)}@${r.name} ${input.slice(caret)}`;
    setInput(next);
    setMention(null);
    requestAnimationFrame(() => {
      const pos = mention.start + r.name.length + 2;
      inputRef.current?.focus();
      inputRef.current?.setSelectionRange(pos, pos);
    });
  }

  async function send(raw: string) {
    const text = raw.trim();
    if (!text || busy) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setInput("");
    setMention(null);
    setBusy(true);
    setStatus("Thinking");
    setLastQuestion(text);
    try {
      const res = await call("/copilot/query", {
        method: "POST",
        body: JSON.stringify({ message: tokenize(text), thread_id: threadId }),
      });
      if (!res.ok || !res.body) {
        const detail = res.status === 429 ? "You've asked a lot in a short time. Wait a few minutes." : "Couldn't reach the copilot.";
        setMessages((m) => [...m, { role: "error", text: detail }]);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i);
          buf = buf.slice(i + 2);
          const event = /^event: (.*)$/m.exec(block)?.[1];
          const data = JSON.parse(/^data: (.*)$/m.exec(block)?.[1] ?? "{}");
          if (event === "status") setStatus(data.text);
          if (event === "answer") {
            setMessages((m) => [...m, { role: "assistant", text: data.text }]);
            if (data.thread_id) setThreadId(data.thread_id);
          }
          if (event === "error") setMessages((m) => [...m, { role: "error", text: data.message }]);
        }
      }
      void loadThreads();
    } catch {
      setMessages((m) => [...m, { role: "error", text: "Couldn't reach the copilot. Check that the backend is running." }]);
    } finally {
      setBusy(false);
      setStatus(null);
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (mention && matches.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const d = e.key === "ArrowDown" ? 1 : -1;
        setMention({ ...mention, index: (mention.index + d + matches.length) % matches.length });
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        pickMention(matches[mention.index]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setMention(null);
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send(input);
    }
  }

  function applySuggestion(s: string) {
    const at = s.indexOf("@");
    setInput(s);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
      const pos = at >= 0 ? at + 1 : s.length;
      inputRef.current?.setSelectionRange(pos, pos);
      if (at >= 0) setMention({ query: "", start: at, index: 0 });
    });
  }

  async function openThread(id: string) {
    const r = await call(`/copilot/threads/${id}`);
    if (!r.ok) return;
    const t = await r.json();
    setThreadId(id);
    setMessages(t.messages.map((m: { role: Msg["role"]; text: string }) => ({ role: m.role, text: m.text })));
    setShowHistory(false);
  }

  async function deleteThread(id: string) {
    await call(`/copilot/threads/${id}`, { method: "DELETE" });
    if (id === threadId) newChat();
    void loadThreads();
  }

  function newChat() {
    setThreadId(null);
    setMessages([]);
    setShowHistory(false);
    inputRef.current?.focus();
  }

  if (!enabled) return null;

  return (
    <>
      {!open && (
        <button className="primary copilot-fab" onClick={() => setOpen(true)} aria-label="Open Copilot">
          ✦ Copilot
        </button>
      )}
      {open && (
        <aside
          className="copilot"
          role="dialog"
          aria-label="FormFlex Copilot"
          onKeyDown={(e) => e.key === "Escape" && !mention && setOpen(false)}
        >
          <header className="copilot-head">
            <strong>✦ Copilot</strong>
            <div className="toolbar" style={{ gap: 8 }}>
              <button onClick={() => setShowHistory((v) => !v)} aria-expanded={showHistory}>
                History
              </button>
              <button onClick={newChat}>New chat</button>
              <button onClick={() => setOpen(false)} aria-label="Close Copilot">
                ✕
              </button>
            </div>
          </header>

          {showHistory ? (
            <div className="copilot-body">
              {threads.length === 0 && <p className="muted">No conversations yet.</p>}
              <ul className="copilot-threads">
                {threads.map((t) => (
                  <li key={t.id}>
                    <button className="copilot-thread" onClick={() => void openThread(t.id)}>
                      {deTokenize(t.preview)}
                    </button>
                    <button onClick={() => void deleteThread(t.id)} aria-label="Delete conversation">
                      Delete
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="copilot-body" aria-live="polite">
              {messages.length === 0 && (
                <div className="copilot-empty">
                  <p className="muted small">Ask about your patients. Answers come only from FormFlex session data.</p>
                  <div className="copilot-suggestions">
                    {SUGGESTIONS.map((s) => (
                      <button key={s} onClick={() => applySuggestion(s)}>
                        {s.replace("@", "@…")}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {messages.map((m, i) => (
                <div key={i} className={`copilot-msg ${m.role}`}>
                  {m.role === "assistant" ? (
                    <>
                      <Markdown text={deTokenize(m.text)} />
                      {m.text.includes(DRAFT_LABEL) && (
                        <button className="small" onClick={() => void navigator.clipboard.writeText(deTokenize(m.text))}>
                          Copy draft
                        </button>
                      )}
                    </>
                  ) : m.role === "error" ? (
                    <>
                      <span>{m.text}</span>
                      {lastQuestion && i === messages.length - 1 && (
                        <button className="small" onClick={() => void send(lastQuestion)}>
                          Try again
                        </button>
                      )}
                    </>
                  ) : (
                    <span>{deTokenize(m.text)}</span>
                  )}
                </div>
              ))}
              {status && <p className="copilot-status muted small">{deTokenize(status)}…</p>}
              <div ref={endRef} />
            </div>
          )}

          <div className="copilot-input">
            {mention && matches.length > 0 && (
              <ul className="copilot-mentions" role="listbox" aria-label="Patients">
                {matches.map((r, i) => (
                  <li key={r.token} role="option" aria-selected={i === mention.index}>
                    <button
                      tabIndex={-1}
                      className={i === mention.index ? "active" : ""}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        pickMention(r);
                      }}
                    >
                      {r.name}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <textarea
              ref={inputRef}
              value={input}
              rows={2}
              maxLength={1000}
              placeholder="Ask about a patient… type @ to mention one"
              aria-label="Message the Copilot"
              onChange={(e) => onInput(e.target.value, e.target.selectionStart)}
              onKeyDown={onKeyDown}
              disabled={busy}
            />
            <button className="primary" onClick={() => void send(input)} disabled={busy || !input.trim()}>
              Send
            </button>
          </div>
          <p className="copilot-foot muted">
            Use @ to mention patients so names stay out of the AI. AI-generated from FormFlex data. Review before
            use. Not medical advice.
          </p>
        </aside>
      )}
    </>
  );
}

/** Tiny markdown: paragraphs, "- " bullets, **bold**. Rendered as React nodes (no innerHTML). */
function Markdown({ text }: { text: string }) {
  const BULLET = /^\s*[-*•] /;
  const out: ReactNode[] = [];
  let para: string[] = [];
  let list: string[] = [];
  const flush = () => {
    if (para.length)
      out.push(
        <p key={out.length}>
          {para.map((l, j) => (
            <Fragment key={j}>
              {j > 0 && <br />}
              {inline(l)}
            </Fragment>
          ))}
        </p>,
      );
    if (list.length)
      out.push(
        <ul key={out.length}>
          {list.map((l, j) => (
            <li key={j}>{inline(l)}</li>
          ))}
        </ul>,
      );
    para = [];
    list = [];
  };
  for (const line of text.split("\n")) {
    if (!line.trim()) flush();
    else if (BULLET.test(line)) {
      if (para.length) flush(); // a heading line before the list becomes its own paragraph
      list.push(line.replace(BULLET, ""));
    } else {
      if (list.length) flush();
      para.push(line);
    }
  }
  flush();
  return <>{out}</>;
}

function inline(s: string): ReactNode[] {
  return s.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part,
  );
}
