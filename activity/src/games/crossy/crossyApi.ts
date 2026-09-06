// Tiny local client for the Crossy endpoints (cogs/activity_api.py):
//   POST /api/games/crossy/score        { distance } -> ScoreResult
//   GET  /api/games/crossy/leaderboard            -> { leaderboard: CrossyRow[] }
//
// We may not edit the shared api.ts, so this mirrors its auth pattern: real
// Discord sends a Bearer token; mock mode relies on the dev-proxy secret and
// passes the dev user_id in the POST body. NOTE the snowflake user_id stays a
// STRING (JS can't safely hold it as a number); the bot parses it with int().
// The GET also carries the Authorization header so the server can resolve a
// (non-required) user outside mock mode.

import type { Session } from "../../discord";

export interface CrossyScoreResult {
  success: boolean;
  reason?: string;
  distance: number;
  reward: number;
  daily_earned: number;
  daily_cap: number;
  best: number;
  improved: boolean;
  new_balance: number | null;
  audit_id: string | null;
}

export interface CrossyRow {
  user_id: number;
  username: string;
  best: number;
}

function authHeaders(session: Session): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  return headers;
}

export async function submitCrossyScore(session: Session, distance: number): Promise<CrossyScoreResult> {
  const res = await fetch("/api/games/crossy/score", {
    method: "POST",
    headers: authHeaders(session),
    body: JSON.stringify({
      distance: Math.round(distance),
      // mock-mode trusted path needs the dev user_id (string!) in the body.
      ...(session.mock ? { user_id: session.userId } : {}),
    }),
  });
  return res.json().catch(() => ({
    success: false,
    reason: `HTTP ${res.status}`,
    distance: Math.round(distance),
    reward: 0,
    daily_earned: 0,
    daily_cap: 0,
    best: Math.round(distance),
    improved: false,
    new_balance: null,
    audit_id: null,
  })) as Promise<CrossyScoreResult>;
}

export async function getCrossyLeaderboard(session: Session): Promise<CrossyRow[]> {
  const res = await fetch("/api/games/crossy/leaderboard", {
    method: "GET",
    headers: authHeaders(session),
  });
  if (!res.ok) return [];
  const data = (await res.json().catch(() => ({ leaderboard: [] }))) as { leaderboard?: CrossyRow[] };
  return data.leaderboard ?? [];
}
