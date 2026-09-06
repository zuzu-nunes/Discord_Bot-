// Tiny local client for the Aim Trainer endpoints (cogs/activity_api.py):
//   POST /api/games/aimtrainer/score        { score } -> AimScoreResult
//   GET  /api/games/aimtrainer/leaderboard          -> { leaderboard: AimRow[] }
//
// We may not edit the shared api.ts, so this mirrors its auth pattern (see
// crossyApi.ts): real Discord sends a Bearer token; mock mode relies on the
// dev-proxy secret and passes the dev user_id (a STRING — JS can't safely hold
// a snowflake as a number) in the POST body. The competitive run is scored
// entirely client-side; the server only sanity-bounds the submitted total.

import type { Session } from "../../discord";

export interface AimScoreResult {
  success: boolean;
  reason?: string;
  score: number;
  reward: number;
  daily_earned: number;
  daily_cap: number;
  best: number;
  improved: boolean;
  new_balance: number | null;
  audit_id: string | null;
}

export interface AimRow {
  user_id: number;
  username: string;
  best: number;
}

function authHeaders(session: Session): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  return headers;
}

export async function submitAimScore(session: Session, score: number): Promise<AimScoreResult> {
  const res = await fetch("/api/games/aimtrainer/score", {
    method: "POST",
    headers: authHeaders(session),
    body: JSON.stringify({
      score: Math.round(score),
      // mock-mode trusted path needs the dev user_id (string!) in the body.
      ...(session.mock ? { user_id: session.userId } : {}),
    }),
  });
  return res.json().catch(() => ({
    success: false,
    reason: `HTTP ${res.status}`,
    score: Math.round(score),
    reward: 0,
    daily_earned: 0,
    daily_cap: 0,
    best: Math.round(score),
    improved: false,
    new_balance: null,
    audit_id: null,
  })) as Promise<AimScoreResult>;
}

export async function getAimLeaderboard(session: Session): Promise<AimRow[]> {
  const res = await fetch("/api/games/aimtrainer/leaderboard", {
    method: "GET",
    headers: authHeaders(session),
  });
  if (!res.ok) return [];
  const data = (await res.json().catch(() => ({ leaderboard: [] }))) as { leaderboard?: AimRow[] };
  return data.leaderboard ?? [];
}
