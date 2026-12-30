import { useState, type FormEvent } from "react";
import { describeError } from "../../lib/useAsync";
import { api, type SessionAskCitation } from "../../services/api";
import { Icon } from "../../ui/Icon";
import { Button } from "../../ui/primitives";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  citations?: SessionAskCitation[];
}

function renderFormatted(text: string) {
  return text.split("\n").map((line, idx) => {
    const parts = line.split(/(\*\*[^*]+\*\*)/g);
    return (
      <p key={idx} className={line.trim() ? "leading-7" : "h-2"}>
        {parts.map((part, pIdx) =>
          part.startsWith("**") && part.endsWith("**") ? (
            <strong key={pIdx} className="font-bold text-text">
              {part.slice(2, -2)}
            </strong>
          ) : (
            <span key={pIdx}>{part}</span>
          ),
        )}
      </p>
    );
  });
}

export function AskTab({
  packId,
  quickPrompts,
  onJumpToSegment,
}: {
  packId: number;
  quickPrompts: string[];
  onJumpToSegment: (segmentId: string) => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = async (questionText: string) => {
    const q = questionText.trim();
    if (!q || busy) return;
    setError(null);
    setBusy(true);
    setInput("");
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", text: q };
    setMessages((prev) => [...prev, userMsg]);
    try {
      const res = await api.askSession(packId, q);
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: res.answer,
          citations: res.citations,
        },
      ]);
    } catch (err) {
      setError(describeError(err) || "پاسخ‌گویی انجام نشد. دوباره تلاش کنید.");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(input);
  };

  return (
    <div className="space-y-4" dir="rtl">
      {messages.length === 0 ? (
        <div className="rounded-2xl border border-line bg-surface p-6 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand/10 text-brand">
            <Icon name="spark" size={22} />
          </div>
          <h3 className="mt-3 text-base font-bold text-text">از این جلسه هرچی می‌خوای بپرس</h3>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-6 text-muted">
            جواب را مستقیماً از حرف خود استاد و محتوای علمی جزوه پیدا می‌کنم؛ اگر بپرسی «استاد کجا
            گفت…»، دقیقاً ساعتش را هم می‌آورم تا مستقیم رویش بزنی.
          </p>

          <div className="mx-auto mt-5 grid max-w-xl gap-2.5">
            {quickPrompts.map((prompt) => (
              <button
                key={prompt}
                type="button"
                disabled={busy}
                onClick={() => void send(prompt)}
                className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-surface2/60 px-4 py-3 text-right text-sm font-medium text-text transition hover:border-brand/50 hover:bg-brand/5"
              >
                <span>{prompt}</span>
                <Icon name="spark" size={16} className="shrink-0 text-brand" />
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-2xl border p-4 text-sm ${
                msg.role === "user"
                  ? "ms-8 border-brand/30 bg-brand/10 text-text"
                  : "me-4 border-line bg-surface text-text"
              }`}
            >
              <div className="mb-1 text-[11px] font-semibold text-muted">
                {msg.role === "user" ? "پرسش شما" : "دستیار علمی گاماس"}
              </div>
              <div className="space-y-1">{renderFormatted(msg.text)}</div>

              {msg.citations && msg.citations.length > 0 && (
                <div className="mt-3 space-y-1.5 border-t border-line pt-2.5">
                  <div className="text-[11px] font-semibold text-muted">ارجاع به سخنان استاد:</div>
                  <div className="flex flex-wrap gap-1.5">
                    {msg.citations.map((cit, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => cit.segment_id && onJumpToSegment(cit.segment_id)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-brand/30 bg-brand/5 px-2.5 py-1 text-xs font-medium text-brand hover:bg-brand hover:text-white"
                      >
                        <span>▶</span>
                        <span className="nums">{cit.timestamp}</span>
                        <span>· {cit.speaker}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {error && (
        <p className="text-xs text-bad" role="alert">
          {error}
        </p>
      )}

      <form onSubmit={handleSubmit} className="flex items-center gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="مثلاً: استاد دربارهٔ منع مصرف متفورمین کجا و چی گفت؟"
          maxLength={1000}
          className="min-h-[46px] flex-1 rounded-2xl border border-line bg-surface px-4 text-sm text-text placeholder:text-faint focus:border-brand/60 focus:outline-none"
        />
        <Button type="submit" variant="primary" icon="send" disabled={busy || !input.trim()}>
          {busy ? "در حال جست‌وجو…" : "بپرس"}
        </Button>
      </form>
    </div>
  );
}
