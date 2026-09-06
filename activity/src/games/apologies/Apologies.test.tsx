import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Apologies } from "./Apologies";
import { installMockWebSocket, MockWebSocket } from "../../test/mockWebSocket";
import type { Session } from "../../discord";
import type { APState, Move, Player } from "./types";
import { trackCell, rotate, safetyCell, homeCell, GRID, TRACK } from "./geometry";

function session(over: Partial<Session> = {}): Session {
  return {
    accessToken: "",
    userId: "1",
    username: "tester",
    instanceId: "i",
    guildId: null,
    mock: true,
    ...over,
  };
}

const GEOMETRY = {
  track: 60,
  quadrant: 15,
  safety: 5,
  pawns: 4,
  start_exit: [4, 19, 34, 49],
  home_entry: [2, 17, 32, 47],
  colour_names: ["Red", "Blue", "Yellow", "Green"],
  slides: [
    { colour: 0, start: 1, end: 4, path: [1, 2, 3, 4] },
    { colour: 1, start: 16, end: 19, path: [16, 17, 18, 19] },
  ],
};

function player(over: Partial<Player> = {}): Player {
  return {
    pid: "ap1",
    name: "tester",
    colour: 0,
    colour_name: "Red",
    pawns: [
      { zone: "start", idx: 0 },
      { zone: "start", idx: 0 },
      { zone: "start", idx: 0 },
      { zone: "start", idx: 0 },
    ],
    home: 0,
    bumps: 0,
    out: false,
    ...over,
  };
}

function move(over: Partial<Move> = {}): Move {
  return {
    id: "fwd:0:3",
    kind: "forward",
    label: "Pawn 1: forward 3",
    pawn: 0,
    steps: 3,
    effects: { dest: [{ pawn: 0, pos: { zone: "track", idx: 13 } }], bumps: [], slide: false },
    ...over,
  };
}

function state(over: Partial<APState> = {}): APState {
  return {
    type: "state",
    phase: "waiting",
    you: "ap1",
    pawn_count: 4,
    players: [player()],
    turn: null,
    turn_name: null,
    your_turn: false,
    card: null,
    card_label: null,
    your_moves: [],
    needs_draw: false,
    winner: null,
    winner_name: null,
    last_action: null,
    deck_left: 45,
    turns_taken: 0,
    log: [],
    geometry: GEOMETRY,
    stake: 100,
    pot: 100,
    host_pid: "ap1",
    can_start: false,
    min_players: 2,
    max_players: 4,
    ...over,
  };
}

/** Render, sit down, and push one state frame. */
function sitDown(over: Partial<APState> = {}) {
  render(<Apologies session={session()} onBack={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: /sit at table/i }));
  const ws = MockWebSocket.last();
  ws.open();
  ws.receive(state(over));
  return ws;
}

function playingState(over: Partial<APState> = {}): Partial<APState> {
  return {
    phase: "playing",
    players: [
      player({ pawns: [{ zone: "track", idx: 10 }, { zone: "start", idx: 0 }, { zone: "start", idx: 0 }, { zone: "start", idx: 0 }] }),
      player({ pid: "ap2", name: "Bob", colour: 2, colour_name: "Yellow" }),
    ],
    turn: "ap1",
    turn_name: "tester",
    your_turn: true,
    card: "3",
    card_label: "3 — move 3",
    your_moves: [move()],
    pot: 200,
    can_start: true,
    ...over,
  };
}

// ── board geometry (pure, no rendering) ──────────────────────────────────
describe("Apologies board geometry", () => {
  it("walks 60 distinct perimeter cells of a 16x16 grid", () => {
    const seen = new Set<string>();
    for (let i = 0; i < TRACK; i++) {
      const cell = trackCell(i);
      expect(cell.r === 0 || cell.r === GRID - 1 || cell.c === 0 || cell.c === GRID - 1).toBe(true);
      seen.add(`${cell.r},${cell.c}`);
    }
    expect(seen.size).toBe(TRACK);
  });

  it("keeps consecutive track squares adjacent, all the way round the wrap", () => {
    for (let i = 0; i < TRACK; i++) {
      const a = trackCell(i);
      const b = trackCell((i + 1) % TRACK);
      expect(Math.abs(a.r - b.r) + Math.abs(a.c - b.c)).toBe(1);
    }
  });

  it("lays each colour's 15 squares out in one straight run", () => {
    // Corner squares belong to two edges, so "which edge" is ambiguous there.
    // The unambiguous claim is that a quadrant is a straight line: every cell
    // shares a row, or every cell shares a column.
    const edges: string[] = [];
    for (let colour = 0; colour < 4; colour++) {
      const cells = Array.from({ length: 15 }, (_, k) => trackCell(colour * 15 + k));
      const sameRow = cells.every((c) => c.r === cells[0].r);
      const sameCol = cells.every((c) => c.c === cells[0].c);
      expect(sameRow || sameCol).toBe(true);
      edges.push(sameRow ? `row${cells[0].r}` : `col${cells[0].c}`);
    }
    // ...and the four runs are four different edges of the board.
    expect(new Set(edges).size).toBe(4);
    expect(new Set(edges)).toEqual(
      new Set(["row0", `col${GRID - 1}`, `row${GRID - 1}`, "col0"]),
    );
  });

  it("rotating the track four times is the identity", () => {
    for (let i = 0; i < TRACK; i++) {
      expect(rotate(trackCell(i), 4)).toEqual(trackCell(i));
    }
  });

  it("hangs each safety lane off its own colour's home-entry square", () => {
    for (let colour = 0; colour < 4; colour++) {
      const entry = trackCell(GEOMETRY.home_entry[colour]);
      const first = safetyCell(colour, 0);
      expect(Math.abs(entry.r - first.r) + Math.abs(entry.c - first.c)).toBe(1);
    }
  });

  it("runs each safety lane inward in a straight line ending at Home", () => {
    for (let colour = 0; colour < 4; colour++) {
      const cells = Array.from({ length: 5 }, (_, i) => safetyCell(colour, i));
      for (let i = 1; i < cells.length; i++) {
        const a = cells[i - 1];
        const b = cells[i];
        expect(Math.abs(a.r - b.r) + Math.abs(a.c - b.c)).toBe(1);
      }
      const last = cells[cells.length - 1];
      const home = homeCell(colour);
      expect(Math.abs(last.r - home.r) + Math.abs(last.c - home.c)).toBe(1);
    }
  });

  it("never puts a safety lane or Home on top of the track", () => {
    const trackCells = new Set(
      Array.from({ length: TRACK }, (_, i) => {
        const cell = trackCell(i);
        return `${cell.r},${cell.c}`;
      }),
    );
    for (let colour = 0; colour < 4; colour++) {
      for (let i = 0; i < 5; i++) {
        const cell = safetyCell(colour, i);
        expect(trackCells.has(`${cell.r},${cell.c}`)).toBe(false);
      }
      const home = homeCell(colour);
      expect(trackCells.has(`${home.r},${home.c}`)).toBe(false);
    }
  });

  it("gives each colour its own furniture — no two colours share a cell", () => {
    const seen = new Set<string>();
    for (let colour = 0; colour < 4; colour++) {
      const cells = [...Array.from({ length: 5 }, (_, i) => safetyCell(colour, i)), homeCell(colour)];
      for (const cell of cells) {
        const key = `${cell.r},${cell.c}`;
        expect(seen.has(key)).toBe(false);
        seen.add(key);
      }
    }
  });
});

// ── screen behaviour ─────────────────────────────────────────────────────
describe("Apologies", () => {
  beforeEach(() => {
    installMockWebSocket();
  });

  it("shows the join splash before sitting down", () => {
    render(<Apologies session={session()} onBack={() => {}} />);
    expect(screen.getByText("🎯 Apologies")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sit at table/i })).toBeInTheDocument();
  });

  it("calls onBack from the splash back button", () => {
    const onBack = vi.fn();
    render(<Apologies session={session()} onBack={onBack} />);
    fireEvent.click(screen.getByRole("button", { name: /back/i }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("refuses a non-positive stake without opening a socket", () => {
    render(<Apologies session={session()} onBack={() => {}} />);
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: /sit at table/i }));
    expect(screen.getByText(/positive stake/i)).toBeInTheDocument();
    expect(MockWebSocket.instances.length).toBe(0);
  });

  it("sends a join carrying the stake", () => {
    const ws = sitDown();
    expect(JSON.parse(ws.sent[0])).toMatchObject({
      type: "join",
      stake: 100,
      user_id: "1",
    });
  });

  it("shows the lobby with the pot and a disabled start button", () => {
    sitDown();
    expect(screen.getByText("Lobby")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /start game/i })).toBeDisabled();
  });

  it("lets the host pick a shorter game", () => {
    const ws = sitDown();
    fireEvent.click(screen.getByRole("button", { name: "3" }));
    expect(JSON.parse(ws.sent[ws.sent.length - 1])).toEqual({ type: "pawns", count: 3 });
  });

  it("does not let a non-host change the pawn count", () => {
    sitDown({ host_pid: "ap9" });
    expect(screen.getByRole("button", { name: "3" })).toBeDisabled();
  });

  it("renders the board and the drawn card once play starts", () => {
    const { container } = render(<Apologies session={session()} onBack={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /sit at table/i }));
    const ws = MockWebSocket.last();
    ws.open();
    ws.receive(state(playingState()));
    expect(screen.getByRole("img", { name: /apologies board/i })).toBeInTheDocument();
    // Query the card face directly — bare "3" also matches pawn numbers.
    expect(container.querySelector(".ap-card__face")?.textContent).toBe("3");
    expect(screen.getByText("3 — move 3")).toBeInTheDocument();
    expect(screen.getByText("Your turn")).toBeInTheDocument();
  });

  it("sends only a move id when a move is picked", () => {
    const ws = sitDown(playingState());
    fireEvent.click(screen.getByRole("button", { name: /forward 3/i }));
    expect(JSON.parse(ws.sent[ws.sent.length - 1])).toEqual({ type: "play", move: "fwd:0:3" });
  });

  it("offers a draw button when the turn needs a card", () => {
    const ws = sitDown(playingState({ card: null, card_label: null, your_moves: [], needs_draw: true }));
    fireEvent.click(screen.getByRole("button", { name: /draw a card/i }));
    expect(JSON.parse(ws.sent[ws.sent.length - 1])).toEqual({ type: "draw" });
  });

  it("flags a move that would sweep your own pawn", () => {
    sitDown(
      playingState({
        your_moves: [
          move({
            id: "fwd:0:1",
            label: "Pawn 1: forward 1",
            effects: {
              dest: [{ pawn: 0, pos: { zone: "track", idx: 4 } }],
              bumps: [{ pid: "ap1", pawn: 1, mine: true }],
              slide: true,
            },
          }),
        ],
      }),
    );
    expect(screen.getByText("slide")).toBeInTheDocument();
    expect(screen.getByText(/costs you a pawn/i)).toBeInTheDocument();
  });

  it("filters the move list to a pawn once you click it", () => {
    sitDown(
      playingState({
        your_moves: [
          move({ id: "fwd:0:3", label: "Pawn 1: forward 3", pawn: 0 }),
          move({ id: "fwd:1:3", label: "Pawn 2: forward 3", pawn: 1 }),
        ],
        players: [
          player({
            pawns: [
              { zone: "track", idx: 10 },
              { zone: "track", idx: 20 },
              { zone: "start", idx: 0 },
              { zone: "start", idx: 0 },
            ],
          }),
          player({ pid: "ap2", name: "Bob", colour: 2, colour_name: "Yellow" }),
        ],
      }),
    );
    expect(screen.getByRole("button", { name: /Pawn 2: forward 3/i })).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Pawn 1" })[0]);
    expect(screen.queryByRole("button", { name: /Pawn 2: forward 3/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Pawn 1: forward 3/i })).toBeInTheDocument();
  });

  it("shows no move buttons while it is someone else's turn", () => {
    sitDown(playingState({ your_turn: false, turn: "ap2", turn_name: "Bob", your_moves: [] }));
    expect(screen.getByText(/Bob is playing/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /forward 3/i })).not.toBeInTheDocument();
  });

  it("announces the winner and the settled amount", () => {
    sitDown(
      playingState({
        phase: "gameover",
        winner: "ap1",
        winner_name: "tester",
        your_turn: false,
        turn: null,
        card: null,
        your_moves: [],
        settle: { net: 100, outcome: "win", audit_id: "A1" },
      }),
    );
    expect(screen.getByText(/You win!/i)).toBeInTheDocument();
    expect(screen.getByText("+100")).toBeInTheDocument();
  });

  it("asks to go back to the lobby for another game", () => {
    const ws = sitDown(
      playingState({
        phase: "gameover",
        winner: "ap2",
        winner_name: "Bob",
        your_turn: false,
        your_moves: [],
        settle: { net: -100, outcome: "loss", audit_id: "A2" },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: /play again/i }));
    expect(JSON.parse(ws.sent[ws.sent.length - 1])).toEqual({ type: "back_to_lobby" });
  });

  it("surfaces a server error without dropping the board", () => {
    const ws = sitDown(playingState());
    ws.receive({ type: "error", error: "Not your turn." });
    expect(screen.getByText(/Not your turn/i)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /apologies board/i })).toBeInTheDocument();
  });
});
