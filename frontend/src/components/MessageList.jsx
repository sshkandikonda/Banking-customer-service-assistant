import { useEffect, useRef } from "react";

const AGENT_NAMES = {
  accounts: "Accounts Agent",
  transactions: "Transaction Agent",
  service: "Service Agent",
};

const SUGGESTIONS = [
  "What is my balance?",
  "Get me my balance along with the last 5 transactions",
  "What was the 890 rupee debit?",
  "Send me a cheque book",
];

export default function MessageList({ messages, sending }) {
  const end = useRef(null);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  return (
    <div className="messages" aria-live="polite">
      {messages.length === 0 && (
        <div className="empty">
          <p>Ask about your accounts. For example:</p>
          <ul>
            {SUGGESTIONS.map((suggestion) => (
              <li key={suggestion}>{suggestion}</li>
            ))}
          </ul>
        </div>
      )}
      {messages.map((message) => (
        <div key={message.id} className={`message ${message.role}`}>
          <p>{message.content}</p>
          {message.agents.length > 0 && (
            <span className="agents">Answered by {message.agents.map((a) => AGENT_NAMES[a] || a).join(", ")}</span>
          )}
        </div>
      ))}
      {sending && <div className="message assistant pending">Thinking…</div>}
      <div ref={end} />
    </div>
  );
}
