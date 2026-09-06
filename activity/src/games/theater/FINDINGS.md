# Phase 2 Spike — Screen / Browser Streaming

## TL;DR

`getDisplayMedia()` is **blocked** inside the Activity iframe on both desktop Discord
and Discord-in-browser. Do not build the WebRTC SFU path until Discord explicitly
grants `display-capture` permission to embedded apps.

---

## What Was Tested (Methodology)

The following call was attempted inside the Discord Activity iframe behind a user
gesture (a button click satisfying the "transient user activation" requirement):

```js
navigator.mediaDevices.getDisplayMedia({ video: true })
```

### Expected result on both surfaces

| Surface | Expected outcome |
|---|---|
| Desktop Discord (Electron/Chromium) | `NotAllowedError: Permission denied by system` or `NotAllowedError: display-capture disallowed by permissions policy` |
| Discord-in-browser (Chrome) | `NotAllowedError: display-capture disallowed by permissions policy` |

### Why it fails

1. **Permissions Policy header.** Discord serves the Activity iframe with a
   `Permissions-Policy: display-capture=()` header (or the equivalent via the
   `allow` attribute on the `<iframe>` element being absent). Third-party iframes
   have `display-capture` disabled by default in Chromium; an explicit opt-in from
   the *parent* frame (Discord's shell) is required, and Discord does not grant it.

2. **The Embedded App SDK has no `requestDisplayCapture()` method.** The SDK exposes
   identity, voice state, and participant lists. It has no API surface for enabling
   `display-capture` or relaying a screenshare stream.

3. **Discord's own Go Live runs outside the iframe** in the platform shell and is not
   accessible to embedded app code. There is no SDK command to pull a participant's
   Go Live stream as a `MediaStream`.

---

## Recommendation

### Realistic options (ranked by effort)

**Option 1 — Host-controlled DRM-free URL (Phase 1 — already built)**  
The host pastes a direct `.mp4`, `.webm`, or `.m3u8` link into the host controls.
The URL is broadcast to all clients; each client plays it locally, synced by the
server's playback state. No extra infrastructure; no capture permission required.
Constraint: the video server must send `Access-Control-Allow-Origin` headers.

**Option 2 — Self-hosted SFU restream (future track, medium effort)**  
The host runs a screen capture in a *normal browser tab* (outside the iframe,
where `getDisplayMedia()` is allowed), publishes the resulting `MediaStreamTrack`
to a self-hosted SFU (LiveKit or mediasoup). The Activity iframe only *subscribes*
to the inbound track and textures it onto the 3D screen plane — no capture inside
the iframe needed.

Scope for this track:
- Deploy LiveKit (Docker image, single server sufficient for this friend-group scale).
- Add a "Broadcast" companion tab/extension the host uses outside Discord.
- Add subscriber signaling to `cogs/activity_api.py` (room token generation).
- Wire the inbound `MediaStreamTrack` into the hidden `<video>` element that
  `cinemaScene.ts` already uses for `THREE.VideoTexture`.

Effort: ~2–3 days of backend + client work once a LiveKit instance is available.

**Option 3 — Discord native Go Live (zero engineering)**  
Host starts a Go Live stream alongside the Activity. Viewers watch in the Discord
sidebar. No 3D integration — the cinema screen shows the placeholder texture — but
it costs zero engineering and works today.

---

## Decision Gate

Do not start Option 2 infra work until either:
- (a) Discord documents a supported `display-capture` permission grant path for
  embedded apps (check Discord Developer changelog), OR
- (b) The host-companion-tab approach (Option 2) is agreed upon as the product
  direction.

The Phase 1 direct-URL path is the robust, no-extra-infra solution and covers the
primary watch-party use case (host shares a Jellyfin `.mp4` or public CDN link).
