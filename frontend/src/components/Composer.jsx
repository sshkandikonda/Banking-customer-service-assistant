import { useState } from "react";

const MAX_LENGTH = 2000;

export default function Composer({ onSend, disabled }) {
  const [draft, setDraft] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || disabled) {
      return;
    }
    const sent = await onSend(text);
    if (sent) {
      setDraft("");
    }
  }

  return (
    <form className="composer" onSubmit={handleSubmit}>
      <input
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        placeholder="Type your question"
        maxLength={MAX_LENGTH}
        aria-label="Message"
        disabled={disabled}
      />
      <button type="submit" disabled={disabled || !draft.trim()}>
        Send
      </button>
    </form>
  );
}
