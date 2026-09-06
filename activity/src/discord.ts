// Discord Embedded App SDK setup + OAuth2 authentication.
//
// Flow (the client secret never touches the browser):
//   1. SDK authorize() -> short-lived `code`
//   2. POST the code to our Python backend (/api/auth/token), which exchanges
//      it for an access_token using the client secret.
//   3. SDK authenticate({ access_token }) -> verified session + user.
//
// The returned access_token is then sent on every economy API call so the
// Python side can verify identity and derive the real user_id server-side.

import { DiscordSDK } from "@discord/embedded-app-sdk";

const CLIENT_ID = import.meta.env.VITE_DISCORD_CLIENT_ID as string;
const DEV_USER_ID = import.meta.env.VITE_DEV_USER_ID as string | undefined;

// The SDK is constructed lazily inside setupDiscord() (real-Discord path only):
// its constructor reads frame/instance query params and can throw outside the
// Discord iframe, so we never build it in mock mode.

export interface Session {
  accessToken: string;
  userId: string;
  username: string;
  /** Discord Activity instance id — the shared-session key for multiplayer. */
  instanceId: string;
  /** The server (guild) the activity was launched in. Null only in a DM/Group
   * DM (no server) — used to keep invites strictly server-scoped. */
  guildId: string | null;
  /** True when running outside Discord in local dev (mock) mode. */
  mock: boolean;
  /** True for a signed-out visitor who opened the site in a normal browser and
   * chose "Skip sign-in". There is NO identity behind this session: `userId` is
   * empty and no token is sent, so anything touching the economy is off-limits.
   * Optional so the dozens of existing Session literals (tests, mock mode) stay
   * valid — treat `undefined` as "a real signed-in session". */
  guest?: boolean;
}

let cached: Session | null = null;
// The live SDK instance (real-Discord path only); used for native commands like
// the invite dialog. Null in mock mode.
let sdkInstance: DiscordSDK | null = null;

/** Reject if `p` doesn't settle within `ms`. The Discord SDK handshake
 * (`ready()`/`authorize()`) can hang indefinitely when the iframe is reloaded
 * in place — e.g. after the "Update" toast triggers window.location.reload() —
 * because the parent client doesn't always re-initiate the RPC handshake. A
 * hang there leaves the app stuck on the splash forever; bounding each step
 * turns that into a surfaced, retryable error instead. */
function withTimeout<T>(p: Promise<T>, ms: number, label: string): Promise<T> {
  return Promise.race([
    p,
    new Promise<T>((_, reject) =>
      setTimeout(() => reject(new Error(`${label} timed out — try reloading.`)), ms),
    ),
  ]);
}

const HANDSHAKE_TIMEOUT_MS = 15_000;
// Three shots at the handshake inside roughly the old single budget.
const HANDSHAKE_ATTEMPTS = 3;
const HANDSHAKE_ATTEMPT_MS = 5_000;

/** Wait for the SDK's READY, re-posting the handshake between attempts.
 *
 * The SDK sends exactly ONE handshake postMessage — from its constructor — and
 * `ready()` then waits on the READY event with no timeout and no retry anywhere
 * in it. So a handshake the Discord client doesn't answer is a permanent hang,
 * and that is precisely what reloading in place risks: the client still has an
 * RPC connection registered against this frame_id from before the reload, and
 * doesn't always answer the new document's handshake. Re-posting is the one
 * thing the SDK will never do for us, so we do it here.
 *
 * `handshake()` is marked private in the SDK's types but is a real method on the
 * instance; it only re-sends the same idempotent payload, so calling it again is
 * safe. Guarded so that if a future SDK renames it we degrade to plain waiting
 * rather than throwing. */
async function readyWithHandshakeRetry(sdk: DiscordSDK): Promise<void> {
  for (let attempt = 1; ; attempt++) {
    try {
      await withTimeout(sdk.ready(), HANDSHAKE_ATTEMPT_MS, "Connecting to Discord");
      return;
    } catch (err) {
      if (attempt >= HANDSHAKE_ATTEMPTS) throw err;
      try {
        (sdk as unknown as { handshake?: () => void }).handshake?.();
      } catch {
        /* private API gone — just wait out the next attempt */
      }
    }
  }
}

// A boot already in flight. Without this, a retry (or any second caller) builds
// a SECOND DiscordSDK against the same frame, and the two race on the same RPC
// channel — `cached` is only set at the very end, so it can't serve as the
// guard on its own.
let pending: Promise<Session> | null = null;

/** Establish the Discord session. Safe to call again after a failure — the
 *  in-flight boot is shared, and a failed one is discarded so a retry starts
 *  clean. */
export function setupDiscord(): Promise<Session> {
  if (cached) return Promise.resolve(cached);
  if (!pending) {
    pending = bootDiscord().catch((err) => {
      pending = null;   // let the next caller try again
      throw err;
    });
  }
  return pending;
}

async function bootDiscord(): Promise<Session> {
  if (cached) return cached;

  // ── Local dev (mock) mode ──────────────────────────────────────────────
  // No Discord iframe: skip the SDK entirely and act as the configured dev
  // user. The Vite proxy supplies the trusted shared secret server-side, so no
  // real Discord token is needed. See docs/DISCORD_ACTIVITY_PLAN.md §B.
  if (DEV_USER_ID) {
    cached = {
      accessToken: "",
      userId: DEV_USER_ID,
      username: "dev",
      instanceId: "dev-instance",
      guildId: null,
      mock: true,
    };
    return cached;
  }

  const sdk = new DiscordSDK(CLIENT_ID);
  sdkInstance = sdk;
  await readyWithHandshakeRetry(sdk);

  // 1. Authorize — request the scopes the arcade + bank view need.
  const { code } = await withTimeout(
    sdk.commands.authorize({
      client_id: CLIENT_ID,
      response_type: "code",
      state: "",
      prompt: "none",
      scope: ["identify", "guilds"],
    }),
    HANDSHAKE_TIMEOUT_MS,
    "Authorizing with Discord",
  );

  // 2. Exchange the code for an access token on our backend.
  const res = await withTimeout(
    fetch("/api/auth/token", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    }),
    HANDSHAKE_TIMEOUT_MS,
    "Signing in",
  );
  if (!res.ok) throw new Error(`Token exchange failed: ${res.status}`);
  const { access_token } = await res.json();

  // 3. Authenticate the SDK session.
  const auth = await withTimeout(
    sdk.commands.authenticate({ access_token }),
    HANDSHAKE_TIMEOUT_MS,
    "Authenticating",
  );
  if (!auth) throw new Error("Discord authenticate() returned null");

  cached = {
    accessToken: access_token,
    userId: auth.user.id,
    username: auth.user.username,
    instanceId: sdk.instanceId,
    guildId: sdk.guildId, // null in a DM/Group DM
    mock: false,
  };
  return cached;
}

export function getSession(): Session {
  if (!cached) throw new Error("setupDiscord() has not completed yet");
  return cached;
}

/** True when the page was opened directly in a browser rather than launched as
 * a Discord Activity.
 *
 * `frame_id` is the query param the Embedded App SDK's constructor requires; its
 * absence is exactly why boot fails with "frame_id query param is not defined"
 * on the public URL. Mock mode is excluded — local dev has no frame_id either,
 * but it already has a working identity. */
export function isStandaloneWeb(): boolean {
  if (DEV_USER_ID) return false;
  try {
    return !new URLSearchParams(window.location.search).get("frame_id");
  } catch {
    return false;
  }
}

/** Start a signed-out browsing session for the public web build.
 *
 * Deliberately identity-free: an empty `userId` and no access token, so there is
 * nothing for the client to assert and nothing for the server to trust. The UI
 * restricts a guest to the handful of screens backed by unauthenticated
 * endpoints (see GUEST_SCREENS in App.tsx) — the API is the real boundary
 * either way, since every economy route resolves identity from a token. */
export function startGuestSession(): Session {
  cached = {
    accessToken: "",
    userId: "",
    username: "Guest",
    instanceId: "web",
    guildId: null,
    mock: false,
    guest: true,
  };
  return cached;
}

export type InviteResult = { ok: true } | { ok: false; reason: string };

/** Open Discord's native invite dialog so the player can pull friends into THIS
 * activity instance (the current server voice channel).
 *
 * Deliberately uses `openInviteDialog` (an invite to the current voice channel)
 * rather than `shareLink` (a shareable activity link that could travel outside
 * the server). It is HARD-GATED to a guild context — the activity is for one
 * server only, so we never surface an invite in a DM/Group DM, and the SDK
 * itself throws INVALID_CHANNEL outside a guild. */
export async function inviteToActivity(): Promise<InviteResult> {
  if (!cached || cached.mock || !sdkInstance) {
    return { ok: false, reason: "Invites are only available inside Discord." };
  }
  if (!cached.guildId) {
    // No server context (DM/Group DM) — never invite outside a server.
    return { ok: false, reason: "Launch the activity in a server voice channel to invite." };
  }
  try {
    await sdkInstance.commands.openInviteDialog();
    return { ok: true };
  } catch (e) {
    const msg = String((e as { message?: string })?.message ?? e);
    if (/permission/i.test(msg)) {
      return { ok: false, reason: "You don't have permission to create invites in this channel." };
    }
    if (/channel/i.test(msg)) {
      return { ok: false, reason: "Invites only work in a server voice channel." };
    }
    return { ok: false, reason: "Couldn't open the invite dialog — try again." };
  }
}
