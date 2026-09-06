import { describe, it, expect, afterEach, vi } from "vitest";

const HOME = window.location.href;

function goto(search: string) {
  window.history.replaceState({}, "", `/${search}`);
}

/** Import discord.ts fresh with VITE_DEV_USER_ID set or cleared.
 *
 * It reads that env var into a module-level const at load time, and a developer's
 * own activity/.env sets it — so without both the stub AND a module reset, these
 * assertions would depend on whose machine they run on. */
async function loadDiscord({ devUser = "" }: { devUser?: string } = {}) {
  vi.stubEnv("VITE_DEV_USER_ID", devUser);
  vi.resetModules();
  return import("./discord");
}

afterEach(() => {
  window.history.replaceState({}, "", HOME);
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("isStandaloneWeb", () => {
  it("is true with no frame_id — the param the Discord SDK requires", async () => {
    const { isStandaloneWeb } = await loadDiscord();
    goto("");
    expect(isStandaloneWeb()).toBe(true);
  });

  it("is false when Discord launched us with a frame_id", async () => {
    const { isStandaloneWeb } = await loadDiscord();
    goto("?frame_id=abc123&instance_id=i&platform=desktop");
    expect(isStandaloneWeb()).toBe(false);
  });

  it("treats an empty frame_id as absent", async () => {
    const { isStandaloneWeb } = await loadDiscord();
    goto("?frame_id=");
    expect(isStandaloneWeb()).toBe(true);
  });

  it("is false in local dev (mock) mode, which already has an identity", async () => {
    const { isStandaloneWeb } = await loadDiscord({ devUser: "3852" });
    goto("");
    expect(isStandaloneWeb()).toBe(false);
  });
});

describe("startGuestSession", () => {
  it("carries no identity and no credential", async () => {
    const { startGuestSession } = await loadDiscord();
    const s = startGuestSession();
    expect(s.guest).toBe(true);
    expect(s.userId).toBe("");        // nothing for the client to assert
    expect(s.accessToken).toBe("");   // nothing for the server to trust
    expect(s.mock).toBe(false);       // NOT the dev trusted path
  });

  it("becomes the session api.ts reads", async () => {
    const { startGuestSession, getSession } = await loadDiscord();
    const s = startGuestSession();
    expect(getSession()).toBe(s);
  });
});

// ── boot / handshake recovery ─────────────────────────────────────────────
// The Embedded App SDK posts exactly ONE handshake, from its constructor, and
// ready() then waits on the READY event with no timeout and no retry. Reloading
// the activity iframe in place (what the "Update available" toast does) is
// exactly the case where the Discord client may not answer that one handshake —
// which used to leave the app hanging until a 15s timeout turned it into a dead
// error screen whose only button was another reload.

/** A fake DiscordSDK whose ready() resolves only once the Nth handshake lands. */
function fakeSdkModule(readyOnHandshake: number) {
  let handshakes = 1;                    // the constructor sends the first
  const waiters: Array<() => void> = [];
  const sdk = {
    handshakeCount: () => handshakes,
    handshake() {
      handshakes += 1;
      if (handshakes >= readyOnHandshake) waiters.splice(0).forEach((r) => r());
    },
    ready: () =>
      new Promise<void>((resolve) => {
        if (handshakes >= readyOnHandshake) resolve();
        else waiters.push(resolve);
      }),
    instanceId: "inst",
    guildId: "guild",
    commands: {
      authorize: async () => ({ code: "CODE" }),
      authenticate: async () => ({ user: { id: "42", username: "player" } }),
    },
  };
  return { sdk, DiscordSDK: class { constructor() { return sdk as never; } } };
}

async function loadWithSdk(readyOnHandshake: number) {
  const { sdk, DiscordSDK } = fakeSdkModule(readyOnHandshake);
  vi.doMock("@discord/embedded-app-sdk", () => ({ DiscordSDK }));
  vi.stubEnv("VITE_DEV_USER_ID", "");
  vi.stubEnv("VITE_DISCORD_CLIENT_ID", "cid");
  vi.resetModules();
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: true, json: async () => ({ access_token: "tok" }),
  })) as never);
  const mod = await import("./discord");
  return { mod, sdk };
}

describe("setupDiscord handshake recovery", () => {
  afterEach(() => { vi.doUnmock("@discord/embedded-app-sdk"); vi.unstubAllGlobals(); });

  it("re-posts the handshake when the first one goes unanswered", async () => {
    vi.useFakeTimers();
    try {
      // Only the SECOND handshake gets a reply — the reload case.
      const { mod, sdk } = await loadWithSdk(2);
      goto("?frame_id=abc&instance_id=i&platform=desktop");
      const p = mod.setupDiscord();
      // Burn the first attempt's window so the retry fires.
      await vi.advanceTimersByTimeAsync(5_100);
      const session = await p;
      expect(sdk.handshakeCount()).toBeGreaterThan(1);
      expect(session.userId).toBe("42");
    } finally {
      vi.useRealTimers();
    }
  });

  it("gives up with a labelled error rather than hanging forever", async () => {
    vi.useFakeTimers();
    try {
      const { mod } = await loadWithSdk(999);   // never answers
      goto("?frame_id=abc&instance_id=i&platform=desktop");
      const p = mod.setupDiscord();
      const assertion = expect(p).rejects.toThrow(/Connecting to Discord/);
      await vi.advanceTimersByTimeAsync(60_000);
      await assertion;
    } finally {
      vi.useRealTimers();
    }
  });

  it("shares one in-flight boot, so a retry can't race a second SDK", async () => {
    const { mod } = await loadWithSdk(1);
    goto("?frame_id=abc&instance_id=i&platform=desktop");
    const [a, b] = await Promise.all([mod.setupDiscord(), mod.setupDiscord()]);
    expect(a).toBe(b);
  });

  it("lets a caller retry after a failure instead of latching the error", async () => {
    vi.useFakeTimers();
    try {
      const { mod } = await loadWithSdk(999);
      goto("?frame_id=abc&instance_id=i&platform=desktop");
      const first = mod.setupDiscord();
      const failed = expect(first).rejects.toThrow();
      await vi.advanceTimersByTimeAsync(60_000);
      await failed;
      // A failed boot must not be cached — the next call starts a fresh one.
      const second = mod.setupDiscord();
      expect(second).not.toBe(first);
      const alsoFailed = expect(second).rejects.toThrow();
      await vi.advanceTimersByTimeAsync(60_000);
      await alsoFailed;
    } finally {
      vi.useRealTimers();
    }
  });
});
