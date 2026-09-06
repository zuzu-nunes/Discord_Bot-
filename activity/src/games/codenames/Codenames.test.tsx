import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Codenames } from "./Codenames";
import { installMockWebSocket, MockWebSocket } from "../../test/mockWebSocket";
import type { Session } from "../../discord";

const session: Session = {
  accessToken: "",
  userId: "123",
  username: "tester",
  instanceId: "inst-1",
  guildId: null,
  mock: true,
};

// A minimal in-progress (guessing) board the client can render.
function guessingState() {
  return {
    phase: "guessing",
    you: "cn1",
    your_team: "red",
    your_role: "guesser",
    board: Array.from({ length: 25 }, (_, i) => ({ word: `WORD${i}`, revealed: false })),
    teams: {
      red: [{ pid: "cn1", name: "tester", is_spymaster: false, is_you: true }],
      blue: [{ pid: "cn2", name: "Sam", is_spymaster: false, is_you: false }],
    },
    turn_team: "red",
    clue: { word: "OCEAN", number: 2, guesses_left: 3 },
    remaining: { red: 8, blue: 9 },
    starting_team: "red",
    winner: null,
    assassin_hit: false,
    log: ["Game on"],
    stake: 100,
    pot: 200,
    settle: null,
  };
}

describe("Codenames (WS client)", () => {
  function joinAndDeal() {
    installMockWebSocket();
    render(<Codenames session={session} onBack={() => {}} />);
    fireEvent.click(screen.getByText("Sit at table")); // opens the socket
    const ws = MockWebSocket.last();
    ws.open(); // server accepts → client sends its join payload
    return ws;
  }

  it("sends a join payload with the stake and uid in mock mode", () => {
    const ws = joinAndDeal();
    const join = ws.sentMessages().find((m) => m.type === "join");
    expect(join).toBeTruthy();
    expect(join!.stake).toBe(100);
    expect(join!.user_id).toBe("123"); // mock mode sends uid, not a token
  });

  it("renders the board and the active clue from a server state frame", () => {
    const ws = joinAndDeal();
    ws.receive(guessingState());
    // The clue banner and the word grid render.
    expect(screen.getByText(/OCEAN/)).toBeInTheDocument();
    expect(screen.getByText("WORD0")).toBeInTheDocument();
    expect(screen.getByText("WORD24")).toBeInTheDocument();
  });

  it("shows the reconnecting overlay when the socket drops mid-game", () => {
    const ws = joinAndDeal();
    ws.receive(guessingState()); // now an active session
    expect(screen.queryByText(/Reconnecting/i)).not.toBeInTheDocument();
    ws.serverClose(); // connection drops
    expect(screen.getByText(/Reconnecting/i)).toBeInTheDocument();
    // The board is still mounted underneath (player keeps their place).
    expect(screen.getByText("WORD0")).toBeInTheDocument();
  });
});
