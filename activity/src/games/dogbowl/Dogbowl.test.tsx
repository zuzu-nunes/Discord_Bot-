import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Dogbowl } from "./Dogbowl";
import { installMockWebSocket, MockWebSocket } from "../../test/mockWebSocket";
import type { Session } from "../../discord";
import type { DogbowlState } from "./types";

const session: Session = {
  accessToken: "",
  userId: "1",
  username: "Alex",
  instanceId: "i",
  guildId: null,
  mock: true,
};

// A reveal-phase state where Alex (db1) just guessed WRONG, so the server has
// already advanced `guesser` to the next player, Sam (db2). `last_reveal`
// records the real guesser (db1). Regression guard: the reveal panel must
// attribute the guess to Alex (last_reveal.guesser_pid), NOT to the
// already-advanced `state.guesser` (Sam) — the bug fixed this session.
function revealState(): DogbowlState {
  return {
    phase: "reveal",
    you: "db1",
    round_no: 2,
    players: [
      { pid: "db1", name: "Alex", safe: false, animal: "🐕", choice: "keep" },
      { pid: "db2", name: "Sam", safe: false, animal: "🐱", choice: "keep" },
      { pid: "db3", name: "Jo", safe: false, animal: "🦊", choice: "pull" },
    ],
    active_pids: ["db1", "db2", "db3"],
    guesser: "db2", // server already advanced to the next player
    active_count: 3,
    countdown_deadline: null,
    guess_deadline: null,
    your_choice: null,
    your_guess: null,
    last_reveal: {
      choices: { db1: "keep", db2: "keep", db3: "pull" },
      guess: 3,
      count: 2,
      guesser_pid: "db1", // the player who ACTUALLY guessed
      guesser_safe: false,
    },
    guess: 3,
    fingers_on_bowl: 2,
    guesser_safe: false,
    loser: null,
    can_start: false,
    log: ["Round 2: Alex guessed 3 (2 on bowl) — wrong."],
    stake: 100,
    pot: 300,
    settle: null,
  };
}

describe("Dogbowl reveal panel", () => {
  function joinAndReveal() {
    installMockWebSocket();
    render(<Dogbowl session={session} onBack={() => {}} />);
    fireEvent.click(screen.getByText(/Put your finger in/i));
    const ws = MockWebSocket.last();
    ws.open();
    ws.receive(revealState());
    return ws;
  }

  it("attributes the guess to the actual guesser, not the advanced next player", () => {
    joinAndReveal();
    const detail = screen.getByText(
      (_, el) => el?.tagName === "P" && /stayed on the bowl/i.test(el.textContent ?? ""),
    );
    expect(detail.textContent).toMatch(/Alex/); // last_reveal.guesser_pid
    expect(detail.textContent).not.toMatch(/Sam/); // NOT state.guesser (the bug)
  });

  it("names the advanced player as the next guesser", () => {
    joinAndReveal();
    const next = screen.getByText(
      (_, el) => el?.tagName === "P" && /Next guesser/i.test(el.textContent ?? ""),
    );
    expect(next.textContent).toMatch(/Sam/); // state.guesser is correctly the NEXT player
  });
});
