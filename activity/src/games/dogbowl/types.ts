export interface DogbowlPlayer {
  pid: string;
  name: string;
  uid?: number;
  safe: boolean;
  animal: string;
  /** "keep" | "pull" | "hidden" | null — null means not yet submitted or not applicable */
  choice: "keep" | "pull" | "hidden" | null;
}

export interface DogbowlReveal {
  choices: Record<string, "keep" | "pull">;
  guess: number;
  count: number;           // fingers actually on bowl
  guesser_pid: string;
  guesser_safe: boolean;
}

export interface DogbowlSettle {
  net: number;
  outcome: "win" | "loss" | "forfeit";
  audit_id?: string;
}

export type DogbowlPhase =
  | "lobby"
  | "countdown"
  | "guessing"
  | "reveal"
  | "gameover";

export interface DogbowlState {
  phase: DogbowlPhase;
  you: string;
  round_no: number;
  players: DogbowlPlayer[];
  active_pids: string[];
  guesser: string | null;
  active_count: number;
  countdown_deadline: number | null;  // unix seconds
  guess_deadline: number | null;      // unix seconds
  your_choice: "keep" | "pull" | null;
  /** Guesser's pre-submitted guess during countdown (null = not yet submitted) */
  your_guess: number | null;
  last_reveal: DogbowlReveal | null;
  guess: number | null;
  fingers_on_bowl: number | null;
  guesser_safe: boolean | null;
  loser: string | null;
  can_start: boolean;
  log: string[];
  log_base?: number;
  stake: number;
  pot: number;
  settle: DogbowlSettle | null;
}

export const ANIMAL_OPTIONS: { emoji: string; label: string }[] = [
  { emoji: "🐕", label: "Dog" },
  { emoji: "🐱", label: "Cat" },
  { emoji: "🦊", label: "Fox" },
  { emoji: "🐼", label: "Panda" },
  { emoji: "🐻", label: "Bear" },
  { emoji: "🐰", label: "Bunny" },
];
