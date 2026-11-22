import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api.js";
import Chat from "../components/Chat.jsx";

vi.mock("../api.js", async (importOriginal) => ({ ...(await importOriginal()), sendMessage: vi.fn(), endChat: vi.fn() }));

const auth = { token: "tok", name: "Priya Shah" };

function setup() {
  const handlers = { onSignOut: vi.fn(), onSessionLost: vi.fn() };
  render(<Chat auth={auth} {...handlers} />);
  return { user: userEvent.setup(), ...handlers };
}

beforeEach(() => vi.resetAllMocks());

describe("Chat", () => {
  it("shows the reply and which agent answered", async () => {
    api.sendMessage.mockResolvedValue({ session_id: "s1", reply: "Your balance is 84,250.75.", agents: ["accounts"] });
    const { user } = setup();
    await user.type(screen.getByLabelText("Message"), "balance?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Your balance is 84,250.75.")).toBeInTheDocument();
    expect(screen.getByText("Answered by Accounts Agent")).toBeInTheDocument();
    expect(api.sendMessage).toHaveBeenCalledWith("tok", null, "balance?");
  });

  it("keeps the session id for the next turn", async () => {
    api.sendMessage.mockResolvedValue({ session_id: "s1", reply: "ok", agents: [] });
    const { user } = setup();
    for (const text of ["one", "two"]) {
      await user.type(screen.getByLabelText("Message"), text);
      await user.click(screen.getByRole("button", { name: "Send" }));
      await screen.findAllByText("ok");
    }
    expect(api.sendMessage).toHaveBeenLastCalledWith("tok", "s1", "two");
  });

  it("removes the message and shows the error when a turn fails", async () => {
    api.sendMessage.mockRejectedValue(new api.ApiError(503, "The assistant is unavailable right now. Try again shortly."));
    const { user } = setup();
    await user.type(screen.getByLabelText("Message"), "hello there");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
    expect(screen.queryByText("hello there")).not.toBeInTheDocument();
  });

  it("asks the app to sign in again on a 401", async () => {
    api.sendMessage.mockRejectedValue(new api.ApiError(401, "Please sign in again."));
    const { user, onSessionLost } = setup();
    await user.type(screen.getByLabelText("Message"), "hi");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(onSessionLost).toHaveBeenCalled());
  });

  it("starts a fresh conversation after the chat expired (404)", async () => {
    api.sendMessage.mockResolvedValueOnce({ session_id: "s1", reply: "first", agents: [] });
    api.sendMessage.mockRejectedValueOnce(new api.ApiError(404, "This chat has expired. Start a new chat."));
    const { user } = setup();
    await user.type(screen.getByLabelText("Message"), "a");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("first");
    await user.type(screen.getByLabelText("Message"), "b");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByRole("alert");
    expect(screen.queryByText("first")).not.toBeInTheDocument();
  });

  it("ends the server session on New chat", async () => {
    api.sendMessage.mockResolvedValue({ session_id: "s1", reply: "ok", agents: [] });
    api.endChat.mockResolvedValue(null);
    const { user } = setup();
    await user.type(screen.getByLabelText("Message"), "hi");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("ok");
    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(api.endChat).toHaveBeenCalledWith("tok", "s1");
    await waitFor(() => expect(screen.queryByText("ok")).not.toBeInTheDocument());
  });

  it("ends the session and signs out", async () => {
    const { user, onSignOut } = setup();
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(onSignOut).toHaveBeenCalled());
  });

  it("will not send an empty message", async () => {
    setup();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});
