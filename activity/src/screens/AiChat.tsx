import { useEffect, useRef, useState } from "react";
import type { Session } from "../discord";
import { assistantChat, assistantForget } from "../api";
import "./aichat.css";

type Mode = "roast" | "ask";
type CatState = "idle" | "thinking" | "speaking";

interface ChatMsg {
  role: "user" | "cat";
  text: string;
}

const BOT_NAME = "Professor Spanks";

const GREETINGS: Record<Mode, (name: string) => string> = {
  roast: (n) =>
    `Ah, ${n}. You've arrived. I'll try to stay awake.`,
  ask: (n) =>
    `Hello, ${n}. Ask me anything — I'll actually try to help.`,
};

function ProfessorCat({ state }: { state: CatState }) {
  return (
    <div className={`prof-cat state-${state}`}>
      {/* Graduation cap */}
      <div className="cat-cap">
        <div className="cap-top" />
        <div className="cap-board" />
        <div className="cap-tassel" />
      </div>

      {/* Head + ears */}
      <div className="cat-head-wrap">
        <div className="cat-ear left" />
        <div className="cat-ear right" />
        <div className="cat-head">
          <div className="cat-face">
            <div className="cat-eyes">
              <div className="cat-eye left">
                <div className="cat-pupil" />
              </div>
              <div className="cat-eye right">
                <div className="cat-pupil" />
              </div>
            </div>
            <div className="cat-nose" />
            <div className="cat-mouth" />
          </div>
          <div className="cat-whiskers">
            <div className="whisker l1" />
            <div className="whisker l2" />
            <div className="whisker r1" />
            <div className="whisker r2" />
          </div>
        </div>
      </div>

      {/* Body */}
      <div className="cat-body" />
    </div>
  );
}

export function AiChat({ session, onBack }: { session: Session; onBack: () => void }) {
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<Mode>("roast");
  const [catState, setCatState] = useState<CatState>("idle");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [tts, setTts] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const speakTimer = useRef<number | null>(null);

  // Set greeting on mount
  useEffect(() => {
    const name = session.username ?? "you";
    setMessages([{ role: "cat", text: GREETINGS.roast(name) }]);
  }, []);

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  // Update greeting when mode changes (if only the initial greeting is present)
  const prevMode = useRef(mode);
  useEffect(() => {
    if (prevMode.current === mode) return;
    prevMode.current = mode;
    setMessages((m) => {
      if (m.length === 1 && m[0].role === "cat") {
        const name = session.username ?? "you";
        return [{ role: "cat", text: GREETINGS[mode](name) }];
      }
      return m;
    });
  }, [mode]);

  function speak(text: string) {
    if (!tts || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(text);
    utt.pitch = 1.15;
    utt.rate = 0.92;
    window.speechSynthesis.speak(utt);
  }

  async function send() {
    if (!input.trim() || busy) return;
    const text = input.trim();
    setInput("");
    setStatus("");
    setMessages((m) => [...m, { role: "user", text }]);
    setBusy(true);
    setCatState("thinking");

    try {
      const res = await assistantChat(text, mode);
      const reply = res.reply || "…";
      setCatState("speaking");
      setMessages((m) => [...m, { role: "cat", text: reply }]);
      speak(reply);
      // Hold speaking state briefly, then return to idle
      if (speakTimer.current) window.clearTimeout(speakTimer.current);
      speakTimer.current = window.setTimeout(() => setCatState("idle"), 2200);
    } catch {
      setMessages((m) => [...m, {
        role: "cat",
        text: "I seem to be having technical difficulties. Typical.",
      }]);
      setCatState("idle");
    } finally {
      setBusy(false);
      setTimeout(() => inputRef.current?.focus(), 50);
    }
  }

  async function forget() {
    try {
      const res = await assistantForget();
      if (res.success) {
        setMessages([{
          role: "cat",
          text: `Who are you again? I seem to have no memory of you whatsoever. ${mode === "roast" ? "Start fresh. Disappoint me." : "Let's start over. Ask away."}`,
        }]);
        setStatus("🧹 Memory wiped.");
      } else {
        setStatus(`⚠️ ${res.reason ?? "Could not clear memory."}`);
      }
    } catch {
      setStatus("⚠️ Failed to clear memory.");
    }
  }

  function toggleTts() {
    const next = !tts;
    setTts(next);
    if (!next) window.speechSynthesis?.cancel();
  }

  return (
    <div className="aichat">
      <header className="aichat-header">
        <button className="back-btn" onClick={onBack}>← Back</button>
        <h2>🐱 {BOT_NAME}</h2>
        <div className="aichat-mode-toggle">
          <button
            className={`mode-btn ${mode === "roast" ? "active" : ""}`}
            onClick={() => setMode("roast")}
            title="Roast mode — Professor Spanks will not be kind"
          >
            🔥 Roast
          </button>
          <button
            className={`mode-btn ${mode === "ask" ? "active" : ""}`}
            onClick={() => setMode("ask")}
            title="Ask mode — actually helpful"
          >
            🎓 Ask
          </button>
        </div>
      </header>

      <div className="cat-stage">
        <ProfessorCat state={catState} />
      </div>

      {status && <p className="aichat-status muted">{status}</p>}

      <div className="chat-messages">
        {messages.map((m, i) => (
          <div key={i} className={`chat-bubble ${m.role}`}>
            {m.role === "cat" && (
              <span className="bubble-name">{BOT_NAME}</span>
            )}
            <p>{m.text}</p>
          </div>
        ))}

        {busy && (
          <div className="chat-bubble cat">
            <span className="bubble-name">{BOT_NAME}</span>
            <p className="typing-dots">
              <span>•</span>
              <span>•</span>
              <span>•</span>
            </p>
          </div>
        )}

        <div ref={endRef} />
      </div>

      <footer className="aichat-footer">
        <button
          className={`icon-btn ${tts ? "on" : ""}`}
          onClick={toggleTts}
          title={tts ? "Browser TTS on — click to mute" : "Enable browser TTS (reads replies aloud)"}
        >
          {tts ? "🔊" : "🔇"}
        </button>
        <button
          className="icon-btn"
          onClick={forget}
          title="Wipe all memory — Professor Spanks will forget you entirely"
        >
          🧹
        </button>
        <input
          ref={inputRef}
          className="chat-input"
          type="text"
          placeholder={
            mode === "roast"
              ? "Say something you'll regret…"
              : "Ask anything…"
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
          disabled={busy}
          autoFocus
        />
        <button
          className="send-btn"
          onClick={send}
          disabled={busy || !input.trim()}
        >
          {busy ? "…" : "Send"}
        </button>
      </footer>
    </div>
  );
}
