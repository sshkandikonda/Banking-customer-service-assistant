import { useRef, useState } from "react";
import { endChat, sendMessage } from "../api.js";
import Composer from "./Composer.jsx";
import MessageList from "./MessageList.jsx";

export default function Chat({ auth, onSignOut, onSessionLost }) {
  const [messages, setMessages] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const nextId = useRef(1);

  function newMessage(role, content, agents = []) {
    return { id: nextId.current++, role, content, agents };
  }

  async function handleSend(text) {
    const userMessage = newMessage("user", text);
    setMessages((current) => [...current, userMessage]);
    setError("");
    setSending(true);
    try {
      const data = await sendMessage(auth.token, sessionId, text);
      setSessionId(data.session_id);
      setMessages((current) => [...current, newMessage("assistant", data.reply, data.agents)]);
      return true;
    } catch (exception) {
      // A failed turn is not part of the conversation, so the optimistic user line is removed.
      setMessages((current) => current.filter((message) => message.id !== userMessage.id));
      setError(exception.message);
      if (exception.status === 401) {
        onSessionLost();
      }
      if (exception.status === 404) {
        setSessionId(null);
        setMessages([]);
      }
      return false;
    } finally {
      setSending(false);
    }
  }

  async function forget() {
    if (sessionId) {
      try {
        await endChat(auth.token, sessionId);
      } catch {
        // The session expires on the server anyway.
      }
    }
    setSessionId(null);
    setMessages([]);
    setError("");
  }

  async function signOut() {
    await forget();
    onSignOut();
  }

  return (
    <main className="card chat">
      <div className="chat-toolbar">
        <button type="button" className="secondary" onClick={forget} disabled={sending}>
          New chat
        </button>
        <button type="button" className="secondary" onClick={signOut} disabled={sending}>
          Sign out
        </button>
      </div>
      <MessageList messages={messages} sending={sending} />
      {error && <p className="error" role="alert">{error}</p>}
      <Composer onSend={handleSend} disabled={sending} />
    </main>
  );
}
