# Full-stack development and agentic AI

### A concept reference, with a banking assistant as the lab

[ARCHITECTURE.md](ARCHITECTURE.md) is the backend design: the API, the agent, the model, and the bank tools. It is not the plan for the screen. This book does not repeat those diagrams. Open it when backend work needs a Python idea, and open the React chapters when you are building the page.

Build the Python API first. Prove one `POST /chat` reply with an HTTP client before any page exists. The React app comes after that contract is real. The product front end is a React application. A plain HTML page, if you keep one, is only a lab for the browser's own primitives (the DOM, events, and `fetch`). It is not the product UI.

---



## How to use this book

1. Find the concept in the index below.
2. Read the general idea before the lab note.
3. Type a small example yourself when the section shows one. The snippets are illustrations, not files to copy into the project.
4. For backend work, return to the architecture. It says which box to add. This book says how the Python works. For the page, stay in the React chapters. The architecture does not specify the screen.

**Conventions**

- `monospace` marks a name you would type: a file, a function, a field, or a command.
- **Remember** is the one sentence worth keeping from that section.

---



## Concept index


| When you are stuck on                            | Read                                                   |
| ------------------------------------------------ | ------------------------------------------------------ |
| Why the page and the model are separate programs | [Chapter 1](#chapter-1-two-programs)                   |
| Variables, lists, dicts, `if`, loops             | [Chapter 2](#chapter-2-python-values-and-control-flow) |
| Functions, imports, exceptions                   | [Chapter 3](#chapter-3-functions-modules-and-errors)   |
| JSON, files, settings                            | [Chapter 4](#chapter-4-json-files-and-settings)        |
| Requests, status codes, JSON bodies              | [Chapter 5](#chapter-5-http)                           |
| A Python HTTP API                                | [Chapter 6](#chapter-6-a-python-api)                   |
| One call to a local model                        | [Chapter 7](#chapter-7-calling-a-model)                |
| Tools, roles, and the agent loop                 | [Chapter 8](#chapter-8-tools-and-the-agent-loop)       |
| A React component and JSX                        | [Chapter 9](#chapter-9-react-components)               |
| State, events, lists, forms                      | [Chapter 10](#chapter-10-react-state-and-events)       |
| `fetch`, loading, and errors in React            | [Chapter 11](#chapter-11-react-calling-the-api)        |
| What the browser is not allowed to decide        | [Chapter 12](#chapter-12-trust-boundaries)             |
| Which chapter a build step needs                 | [Chapter 13](#chapter-13-concepts-by-build-step)       |
| Which file implements a build step               | [Chapter 14](#chapter-14-where-each-step-lives-in-the-code) |


---



## Chapter 1. Two programs



### The general idea

A web application is at least two programs:

- The **client** runs in the browser. It draws the screen and sends the user's actions.
- The **server** runs on a machine you control. It checks the request, does the work, and sends a response.

They talk over **HTTP**. The client does not reach into the server's memory, and the server does not reach into the page's variables. The only shared thing is the message they agreed to send: a method, a path, and a body.

An **agentic** system adds a third program, the **model**. The model generates language. It can also ask the server to run a **tool**, which is an ordinary function the server already has. The browser never calls the model. The server does.

```text
React page  --HTTP-->  Python API  --HTTP-->  model
                           |
                           +--> Python functions (tools)
```



### In this project

The Python process is the API and the agent. A local model (Ollama) is the model. Bank actions are Python functions the agent may call. Build that process first, and call it with an HTTP client until `POST /chat` returns a reply. The React page is only the client of that reply: it sends the conversation and shows what came back.

**Remember:** build the Python API first. The page displays a contract that already works.

---



## Chapter 2. Python values and control flow



### The general idea

A Python **name** points at a value.

```python
customer_id = "cust_101"
balance = 84250.75
kyc_pending = True
nickname = None
```

`None` means "no value", which is different from `""` or `0`.

A **list** keeps an ordered series. A **dict** keeps named fields.

```python
message = {"role": "user", "content": "What is my balance?"}
messages = [message]
balance_by_account = {"acc_1": 84250.75}
```

Read a field with `message["role"]`. A missing key raises `KeyError`. Use `message.get("account_ref")` when the field is optional. That returns `None` instead of crashing.

`if` chooses a path. `for` walks a series. `while` repeats until a condition fails. An agent loop is a `while` with a counter so it cannot run forever.

```python
rounds = 0
while rounds < 4:
    rounds += 1
```

An f-string builds text from values: `f"Balance for {customer_id}"`.

### In this project

A conversation is a list of dicts. Each dict has `role` and `content`. Tool arguments arrive as a dict. Account records in the lab data file are dicts inside lists. You will read them with keys, not with a database, until a later step adds one.

**Remember:** a chat turn is a dict, and the chat so far is a list of those dicts.

---



## Chapter 3. Functions, modules, and errors



### The general idea

A **function** is a named block with inputs and a return value.

```python
def balance_enquiry(customer_id: str) -> dict:
    return {"account_ref": "acc_1", "balance": 84250.75}
```

The annotations (`str`, `dict`) document the types. Python does not enforce them while the program runs. Pydantic does enforce the types of an HTTP body. That is Chapter 6.

A **module** is a file. `import` loads it.

```python
from app.agent import reply
```

`app.agent` means the file `app/agent.py`. The folder `app/` needs to be a package the interpreter can find, which in practice means you start the program from the project root.

A **virtual environment** is a private folder of installed libraries for this project. Create it, activate it, then install from `requirements.txt`. The libraries are not part of your source. You commit the requirements file, not the environment folder.

An **exception** stops the normal path. Raise one when the caller must handle a failure. Catch one only at the layer that knows what to tell the user.

```python
class ModelUnavailable(Exception):
    pass

try:
    text = call_model(messages)
except ModelUnavailable:
    # The API layer turns this into an HTTP 503.
    raise
```

`raise ... from original` keeps the underlying cause for logs.

Bare `except:` hides bugs. Catch the errors you expect.

### In this project

`reply` is the agent function. Each bank tool is a function. The API function calls `reply` and translates failures into HTTP status codes. A missing model is an exception in the agent and a 503 at the API. A bad request is a 400 or a 422, and it never reaches the model.

**Remember:** raise in the layer that detects the problem, and translate to HTTP only in the API.

---



## Chapter 4. JSON, files, and settings



### The general idea

**JSON** is text that encodes lists, dicts, strings, numbers, booleans, and null. It is the usual body of an HTTP API. Python's `json` module turns text into those values and back.

```python
import json
from pathlib import Path

raw = Path("data/bank.json").read_text()
bank = json.loads(raw)
```

`Path` handles folders without string-gluing paths by hand. A path built from the source file's location still works when you start the program from another directory:

```python
BANK_PATH = Path(__file__).resolve().parents[1] / "data" / "bank.json"
```

JSON has no tuples and no Python classes. A tool result must be a dict or a list of plain values before it is sent back to the model.

**Settings** that change between machines belong in the environment, not in source code.

```python
import os

url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
```

`get` supplies a default. A secret has no safe default. This lab has no API key because the model runs on your machine.

### In this project

The request and the response are JSON. The three demo customers start life as a JSON file (`backend/data/bank.json`) that is loaded into PostgreSQL once, and the services read from the database. `OLLAMA_URL` is an environment variable so the same code can call Ollama on localhost or, later, a container name.

**Remember:** if a value changes per machine, read it from the environment. If it is lab data, read it from a file.

---

## Chapter 5. HTTP

### The general idea

An HTTP **request** has:

- a **method**: `GET` reads, `POST` sends a body and asks the server to do something
- a **path**: `/chat`
- **headers**: `content-type: application/json` tells the server the body is JSON
- a **body**: the JSON text, for `POST`

A **response** has a **status code** and a body.


| Code | Meaning                          | Who produces it                              |
| ---- | -------------------------------- | -------------------------------------------- |
| 200  | The call worked                  | Your route, after a real reply               |
| 400  | The caller broke a business rule | Your code, after Pydantic accepted the shape |
| 422  | The body is the wrong shape      | FastAPI, from the Pydantic model             |
| 404  | That path does not exist         | The framework, when no route matches         |
| 503  | A dependency is down             | Your code, when the model cannot be reached  |


The browser, or any other client, must read the status before it trusts the body. A 503 body is an error report, not an assistant message.

HTTP is stateless. The server forgets the call when the response is sent. Memory of the chat has to be stored on purpose: in the page at first, in a session store in a later architecture step.

### In this project

The page `POST`s to `/api/chat` with an `Authorization: Bearer <token>` header. The body is `{"session_id": ..., "message": "..."}`: only the new message, because the conversation is stored on the server (Step 8). The first turn sends `session_id: null`, and the server returns a new id. The success body is `{"session_id": "...", "reply": "...", "agents": [...]}`. The page appends the reply as an assistant message. On any non-200 status it removes the optimistic user line it added and shows the failure. A 401 signs the customer out. A 404 means the chat expired.

**Remember:** status first, then body. A failed call does not become a chat message.

---

## Chapter 6. A Python API

### The general idea

**FastAPI** maps a URL path to a Python function. **Uvicorn** is the process that listens on a port and runs that app. **Pydantic** checks the JSON body against a class before your function runs.

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()

class ChatMessage(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    messages: list[ChatMessage]

class ChatResponse(BaseModel):
    reply: str

@app.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest) -> ChatResponse:
    if not body.messages:
        raise HTTPException(status_code=400, detail="Send at least one message.")
    return ChatResponse(reply="...")
```

What this buys you:

- A missing field or a wrong type never enters `chat`. FastAPI answers 422.
- `response_model` limits what you send back. Extra fields on the way out are dropped.
- `HTTPException` is how a route reports 400 or 503 with a JSON `detail`.

Validate **shape** in the model. Validate **rules** in the function: the list is not empty, each role is one you allow, the content is not blank, the last message is from the user, the customer id is one you know. Rules that pass the type check and still must fail are 400.

Declare the route before you mount a static-file handler on `/`. A mount on `/` catches every path that was not already a route.

### In this project

`POST /api/chat` in `backend/app/main.py` is the only door the React app uses. `ChatRequest` sets `extra="forbid"`, so a body that tries to send its own `customer_id` gets a 422. The handler takes the customer from the verified token (`Depends(current_identity)`), loads or creates the session, masks the message, calls the coordinator, saves the turn through the session policy, and returns `ChatResponse`. It does not contain a prompt and it does not call bank tools itself. Model and tool-server failures become 503, an expired or foreign session becomes 404, and a used-up conversation budget becomes 429.

**Remember:** the API is a gate. It checks the request, calls one function, and shapes the response.

---



## Chapter 7. Calling a model



### The general idea

A local model is another HTTP server. Your agent is a client of that server. The library for that outbound call in this lab is **HTTPX**.

A chat model takes a list of messages. Each message has a role:


| Role        | Who writes it                  | Purpose                                    |
| ----------- | ------------------------------ | ------------------------------------------ |
| `system`    | Your server, every call        | Fixed instructions the user cannot replace |
| `user`      | The person                     | What they asked                            |
| `assistant` | The model, stored by you       | What it already said                       |
| `tool`      | Your server, after a tool runs | The function result the model must use     |


The system message is prepended on the server. If you accept a `system` message from the browser, the user can rewrite the instructions.

A typical local chat call sends JSON and reads one field back:

```python
payload = {
    "model": "qwen2.5:7b",
    "messages": conversation,
    "stream": False,
}
response = httpx.post(url, json=payload, timeout=60)
response.raise_for_status()
content = response.json()["message"]["content"]
```

`stream: False` waits for the full reply. Streaming is a later refinement. `raise_for_status()` turns an HTTP error from the model server into an exception. A missing `message` key is also a failure. A blank string is a failure. All of those become "the model is unavailable" at the API, which is a 503, not a made-up bank answer.

Timeouts matter. The first call loads the model and can be slow. A hung call must end.

### In this project

Ollama listens for `POST /api/chat`. The reply text is `response["message"]["content"]`. The model name and the URL are server settings. The React app never sees the Ollama URL.

`backend/app/llm.py` has two model paths (Step 10). `OllamaClient` is the self-hosted model, and the sub-agents use it with customer data. The routing call goes to a "third-party" model, and it can only be reached through `RedactingClient`, which redacts every message and refuses tools. In the lab that third-party model is the same Ollama unless `THIRD_PARTY_LLM_URL` is set, so the redaction path still runs on every turn.

**Remember:** the model is a service you call. A failure there is a 503, and the page must not invent a balance to fill the gap.

---



## Chapter 8. Tools and the agent loop



### The general idea

A model that can only talk will invent an answer when it does not know. A **tool** is a Python function the model is allowed to ask for. You send the model a **schema**: the function name, a description, and the arguments. The model either returns text or returns a tool call. It does not run the function. Your process runs it.

One round looks like this:

1. Send the conversation and the tool schemas.
2. If the model returns text, that text is the reply. Stop.
3. If the model returns a tool call, run the matching Python function.
4. Append the result as a `tool` message.
5. Call the model again so it can write the reply from that result.

Stop after a small number of rounds. A loop with no cap is how a bill, or a laptop fan, runs away. The architecture's later cost step is this same idea with measurement.

```python
TOOL_FUNCTIONS = {
    "balance_enquiry": balance_enquiry,
}

def run_tool(name: str, arguments: dict, customer_id: str) -> dict:
    arguments.pop("customer_id", None)
    function = TOOL_FUNCTIONS[name]
    return function(customer_id=customer_id, **arguments)
```

Two rules make this safe to learn on:

- The **name** must be a key you listed. An unknown name is a failed tool call, not a dynamic import.
- The **customer id** comes from the API, which took it from a verified place. If the model puts `customer_id` in the arguments, delete it before the call. The model must not choose whose account it reads.

Arguments can arrive as a dict or as a JSON string, depending on the model server. Parse a string. If parsing fails, treat that call as a tool error and tell the model the arguments were unusable. Do not guess the missing fields.

A tool that cannot do what was asked raises an error the agent turns into a tool result, so the model can say so in plain language. Example: two accounts match and the user did not say which one.

### In this project

The loop is `SubAgent` in `backend/app/agents/subagent.py`. Each sub-agent owns one MCP server (`backend/mcp_servers/`) and reads its tool schemas from that server. `model_tool()` deletes `customer_id` from each schema before the model sees it, and `_run_call()` adds the customer id from the token back in. A tool the authorisation table does not allow is never shown to the model, and a call to it is refused.

Writes (address, cheque book, KYC, credit limit) are the same mechanism as a balance read. The difference is the side effect, so each write tool takes `confirm`. With `confirm=false` the bank returns a summary and changes nothing, and the agent stores that summary as a `pending_action` in the session. A `confirm=true` call is only passed through if the same request was previewed on an earlier turn. Otherwise it is silently downgraded to another preview. The model cannot skip the customer's "yes".

**Remember:** the model picks a name and arguments. Python runs the function. The customer id is yours, not the model's.

---



## Chapter 9. React components



### The general idea

**React** is a library for building a UI out of components. A **component** is a function that returns a description of the screen. You call that function by writing a tag.

```jsx
function Message({ role, content }) {
  return (
    <p>
      <strong>{role}</strong>: {content}
    </p>
  );
}
```

**JSX** is the HTML-like syntax inside JavaScript. It is compiled before the browser runs it. A component name starts with a capital letter. A built-in tag (`p`, `button`, `form`) starts with a lowercase letter.

**Props** are the arguments. `role` and `content` above came from whoever rendered `<Message role="user" content="Hello" />`. Props are read-only. A child asks for new data by calling a function the parent passed down. It does not change the parent's variables.

`{content}` inserts a value as text. React escapes it. A string that contains `<script>` shows up as text on the screen. Do not use `dangerouslySetInnerHTML` for a model reply. The model is untrusted text.

A React app is built by a tool such as **Vite**. Vite serves the app during development and produces static files for a real deploy. The Python process does not compile JSX.

### In this project

The app in `frontend/src/` is this tree: `App` chooses between `SignIn` and `Chat`, and `Chat` renders `MessageList` (the transcript) and `Composer` (the text box and the send button). The product UI is this tree. It is not an HTML file with a script tag.

**Remember:** a component receives props and returns elements. Model text is rendered as text, never as HTML.

---



## Chapter 10. React state and events



### The general idea

**State** is data React should redraw when it changes. A local variable inside the function disappears on the next run and does not redraw anything. `useState` keeps the value and gives you a setter.

```jsx
import { useState } from "react";

function Composer({ onSend }) {
  const [draft, setDraft] = useState("");

  function handleSubmit(event) {
    event.preventDefault();
    const text = draft.trim();
    if (!text) {
      return;
    }
    onSend(text);
    setDraft("");
  }

  return (
    <form onSubmit={handleSubmit}>
      <input
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <button type="submit">Send</button>
    </form>
  );
}
```

This input is **controlled**: React state is the source of truth, and the input displays that state. `onChange` writes every keystroke back. `preventDefault` stops the browser from navigating away on submit.

The parent owns the message list, because the transcript and the send button both depend on it. That is **lifting state**. The child owns only the draft.

```jsx
const [messages, setMessages] = useState([]);

function handleSend(text) {
  setMessages((current) => [...current, { role: "user", content: text }]);
}
```

Pass a function to the setter when the next value depends on the previous one. That update sees the latest list, including when two updates are queued.

Render a list with `map`. Give each item a **key** that is stable for that item. The array index is a weak key if you insert or remove messages in the middle. A role plus content can collide. A counter or an id you assign when the message is created is enough for this lab.

```jsx
{messages.map((message) => (
  <Message key={message.id} role={message.role} content={message.content} />
))}
```

Conditional UI is ordinary JavaScript in the JSX: `disabled={isSending}`, or `{error ? <p>{error}</p> : null}`.

### In this project

`Chat` owns `messages`, `sessionId`, `sending`, and `error`. The messages are only for display. The server keeps the real, masked conversation. `App` owns the sign-in token in state, never in `localStorage`, so a reload signs the customer out. The composer clears itself only after a successful send. The input and the send button stay disabled while a request is in flight, so a double click cannot post two turns.

**Remember:** if the screen must change, the value lives in state. The message list lives in the parent.

---



## Chapter 11. React calling the API



### The general idea

`fetch` returns a promise. In an event handler, `async` / `await` reads more clearly than a chain of `.then`.

```jsx
async function handleSend(text) {
  setError("");
  setIsSending(true);
  try {
    const response = await fetch("/chat", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ messages: nextMessages }),
    });
    if (!response.ok) {
      throw new Error("The assistant is unavailable.");
    }
    const data = await response.json();
    setMessages((current) => [
      ...current,
      { id: nextId(), role: "assistant", content: data.reply },
    ]);
  } catch (exception) {
    setError(exception.message);
  } finally {
    setIsSending(false);
  }
}
```

Check `response.ok` before `response.json()`. A 400 and a 503 can both be JSON, and neither is a reply.

`useEffect` runs code after a render. You need it for work that is not caused by one event: loading a list when the screen first appears, or a subscription. Sending a chat message is caused by a click, so it belongs in the submit handler, not in an effect. An effect that sends on every change of `messages` will loop.

During development the React dev server and the Python server are different ports. The browser would block a cross-origin `fetch` unless you configure CORS. A **proxy** avoids that. Vite forwards `/chat` to `http://127.0.0.1:8000`, so the page calls its own origin. In a later deploy, one host serves the built React files and the API, and the proxy is unnecessary.

Do not put the model URL, a tool schema, or a bank write in the React code. Anyone can read the JavaScript the browser downloaded.

### In this project

`frontend/src/api.js` has the two chat calls: `sendMessage` to `/api/chat` and `endChat` to `/api/chat/end`. Sign-in is not a call the app makes itself: `frontend/src/auth.js` hands it to Keycloak with the `oidc-client-ts` library and gets back a token. Each chat call checks `response.ok` and turns a failure into an `ApiError` with the status. On failure, `Chat` shows the error, removes the optimistic user line, signs out on 401, and starts a fresh chat on 404.

The built app is served by the nginx gateway behind Caddy at `https://localhost:8443`, which forwards `/api` to the assistant and `/auth` to Keycloak. Same origin, so no CORS and no proxy. There is no separate dev server: the sign-in client in Keycloak only allows `https://localhost:8443`, so after an edit you rebuild the page with `docker compose up -d --build edge`.

**Remember:** the click handler calls `/chat`. An effect does not. The dev server proxies that path to Python.

---



## Chapter 12. Trust boundaries



### The general idea

The browser is on the user's machine. Anything it sends can be edited, replayed, or invented. The server treats every field as untrusted input.


| Decision                            | Who makes it                                      |
| ----------------------------------- | ------------------------------------------------- |
| Which words to show                 | The page, from the response                       |
| Whether the body is well formed     | Pydantic                                          |
| Whether the conversation is allowed | The API's rule checks                             |
| Who the customer is                 | The API, from a value it can verify               |
| Which tool runs                     | The agent, from a fixed table                     |
| Whose account a tool reads          | The API's customer id, never the model's argument |
| What the model is instructed to do  | The system prompt, added on the server            |


Escaping in React stops a reply from becoming HTML. It does not stop a reply from being wrong. Wrong balances are a tool and evaluation problem, which is why the architecture adds an evaluation step later.

Authentication, authorisation, session storage, and PII redaction are later boxes in the architecture. The programming idea they all share is already here: the client proposes, the server disposes.

### In this project

The customer signs in to Keycloak, which returns a signed token (an RS256 JWT that lasts five minutes). The API checks the signature, issuer, audience, and expiry in `backend/app/auth.py`, and takes the customer id only from the token. The body cannot carry one. `backend/app/authz.py` then decides which tools that customer may use. Rohan's token carries the `credit_limit_increase` entitlement, so only he can raise a card limit. The tool functions also ignore any customer id the model supplies.

**Remember:** React can ask. Python decides whether the ask is allowed.

---



## Chapter 13. Concepts by build step

The step's design is in the architecture. This table only names the chapters you will need while building it.


| Architecture step                    | Concepts to have open                                                                |
| ------------------------------------ | ------------------------------------------------------------------------------------ |
| 1. Page, API, agent, one model call  | Chapters 1, 2, 5, 6, 7, 9, 10, 11                                                    |
| 2. Bank tools on one agent           | Chapters 3, 4, 8, 12                                                                 |
| 3. Sub-agents with a subset of tools | Chapter 8. The dispatch table splits into three tables                               |
| 4. Coordinator                       | Chapters 3 and 8. One function chooses agents, then combines dict results            |
| 5. MCP servers                       | Chapter 5. A tool call becomes an HTTP call to a server you own                      |
| 6. Authentication                    | Chapters 5 and 12. The API learns the customer from the login, not from the body     |
| 7. Authorisation                     | Chapter 12. A logged-in customer can still be refused a tool                         |
| 8. Session store                     | Chapters 2 and 4. The message list moves from the page's memory into storage         |
| 9. Session write policy              | Chapter 4. Write a masked dict, not the raw tool payload                             |
| 10. PII redaction and two models     | Chapters 7 and 12. Pick the model in Python after redaction                          |
| 11. Evaluation                       | Chapter 3. A test calls the agent with a fixed conversation and checks the tool name |
| 12. Observability                    | Chapter 3. Log the agent, the tool name, and the failure, without logging secrets    |
| 13. Cost tracker                     | Chapter 8. The round cap becomes a measured limit                                    |
| 14. Edge layer                       | Chapter 5. Rate limits and request size sit in front of the same `/chat` contract    |


---

## Chapter 14. Where each step lives in the code

Read a step in the architecture, then open its files here. Every module starts with a short docstring naming its step.

| Step | Files | What to look for |
|---|---|---|
| 1. Chat demo | `backend/app/main.py`, `backend/app/llm.py`, `frontend/src/` | One route, one model client, the React chat |
| 2. Bank APIs as tools | `backend/bank/store.py`, `backend/app/agents/subagent.py` | Plain functions; the tool loop; `customer_id` added by the agent, never the model |
| 3. Domain sub-agents | `backend/app/agents/coordinator.py` (`build_coordinator`), `backend/app/authz.py` (`AGENT_TOOLS`) | Each sub-agent sees only its own server's tools |
| 4. Coordinator | `backend/app/agents/coordinator.py` | Routing to one or more agents, `SKIP`, joining replies |
| 5. MCP servers | `backend/mcp_servers/`, `backend/app/agents/tool_client.py` | `MCPServer` tools; `ToolError` for messages the model may read |
| 6. Authentication | `keycloak/realm-bank.json`, `frontend/src/auth.js`, `backend/app/auth.py` | Authorization code with PKCE; RS256 token checked against Keycloak's keys; the API trusts only the token |
| 7. Authorisation | `backend/app/authz.py` | Deny by default; the entitlement for the high-risk tool |
| 8. Session store | `backend/app/sessions.py` (`SessionStore`) | Encrypted rows in PostgreSQL, owner check, idle and absolute expiry |
| 9. Session write policy | `backend/app/sessions.py` (`SessionPolicy`), `backend/app/redaction.py` (`mask`) | Mask before write; fixed state keys; each agent reads only its `reads` |
| 10. PII redaction, two models | `backend/app/redaction.py` (`redact`), `backend/app/llm.py` (`RedactingClient`) | The router only gets redacted text; sub-agents use the self-hosted model |
| 11. Evaluation suite | `backend/evals/` | `cases.json` and the threshold that fails the run |
| 12. Observability | `backend/app/observability.py`, `backend/app/tracing.py`, `backend/app/audit.py`, `observability/` | JSON events with a trace id; no message text in logs; metrics, dashboard, traces, alerts; the audit log |
| 13. Cost tracker | `backend/app/cost.py` | Caps per turn and per conversation; `BudgetExceeded` |
| 14. Edge layer | `caddy/Caddyfile`, `edge/nginx.conf.template`, `edge/Dockerfile` | TLS, rate limits, body size, WAF rules, security headers, `/metrics` hidden |

Two things the code taught while it was built:

- **An error inside an open MCP connection comes out wrapped.** The MCP client runs inside a task group, which re-raises any error as an `ExceptionGroup`. `SubAgent.run` holds the error until the connection closes and then raises the original, so a model outage is still a 503.
- **Evaluation finds what unit tests cannot.** The first live run failed two cases. The model searched the narration text for "890" instead of matching the amount, and it quoted its own system prompt when asked. The fixes were an `amount` filter on the tool and a server-side output guard (`leaks_instructions`). A prompt sentence alone would not have been enough. A third bug, a follow-up that lost which account the customer meant, showed up in a manual two-turn test and became an evaluation case.
- **A gateway can remember a dead address.** nginx looks up `api` and Keycloak once when it starts. After a rebuild gave those containers new addresses, every sign-in returned 502. `edge/nginx.conf.template` now uses Docker's DNS (`resolver 127.0.0.11`) and puts the upstream in a variable, so the name is looked up again on later requests.

---



## Check yourself

Short questions. The answer is the chapter named, not a trick.

1. Why does the React app not call Ollama directly? Chapter 1 and Chapter 12.
2. Why is a blank model reply a 503 and not an assistant message? Chapter 7.
3. Why delete `customer_id` from tool arguments? Chapter 8.
4. Why does a missing JSON field return 422 without running your route? Chapter 6.
5. Why is the message list state in the parent, and the draft in the composer? Chapter 10.
6. Why is send handled in the submit function and not in `useEffect`? Chapter 11.

---



## Appendix E. Refinements

Decisions this book records, newest last.


| Topic                      | What the course now says                                                                                                                                                                       |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| React and Python reference | The product front end is React and the back end is Python. This file is the concept reference for both. A plain HTML page is only a lab for the DOM and `fetch`, not the product UI.           |
| What to build first        | Build the Python API first and prove `POST /chat` with an HTTP client. `docs/ARCHITECTURE.md` is the backend design. The React page is a separate client, built after the API returns a reply. |
| Whole project built        | All 14 steps exist in `backend/`, `frontend/`, and `edge/`. Steps 10, 11, and 14 are still local stand-ins: Ollama standing in for the third-party model, an evaluation run that is not in CI, and nginx standing in for a managed WAF. Steps 6 and 12 now use Keycloak and a real metrics, dashboard, and tracing stack, and the data is in PostgreSQL. See `docs/ARCHITECTURE.md`, "Beyond the 14 steps". |
| The chat contract          | `POST /api/chat` takes `{session_id, message}` with a bearer token. The page no longer sends the whole conversation or a customer id. |
| Writes need a preview      | Every write tool previews with `confirm=false`. A confirmed write is accepted only if the same request was previewed on an earlier turn. |
| MCP SDK version            | The code uses `mcp` 2.x: `MCPServer` (formerly `FastMCP`) and `mcp.Client`. |


