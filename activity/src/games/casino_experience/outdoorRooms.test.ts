import { describe, it, expect } from "vitest";
import { ROOMS, roomAt } from "./layout";

// The scene picks between the warm interior environment and the cool night one
// from RoomSpec.outdoor (see CasinoScene.isOutdoors). Getting it wrong doesn't
// throw — it just reflects casino ceiling lamps onto the open plaza, or lights a
// roof deck like a lounge — so the flag is guarded here rather than left to be
// noticed by eye. The casino is actively being extended, which is exactly the
// condition under which a hand-maintained list like this rots.

describe("outdoor room flags", () => {
  it("marks the open-air areas outdoor", () => {
    const outdoor = ROOMS.filter((r) => r.outdoor).map((r) => r.id).sort();
    expect(outdoor).toEqual(["courtyard", "roofdeck"]);
  });

  it("does not mark enclosed rooms outdoor", () => {
    // obsdeck reads like a deck but is enclosed (it gets a ceiling slab, since
    // buildFloorAndCeiling only skips rooms flagged `open`), so it stays indoors.
    for (const id of ["hall", "bar", "salon", "nightclub", "obsdeck", "golf", "roofrest"]) {
      const room = ROOMS.find((r) => r.id === id);
      expect(room, `room ${id} missing`).toBeTruthy();
      expect(room!.outdoor, `${id} should not be outdoor`).toBeFalsy();
    }
  });

  it("keeps `outdoor` distinct from the structural `open` flag", () => {
    // `open` means "no ceiling slab"; `outdoor` means "under the night sky".
    // The courtyard is the case that proves they aren't interchangeable: it is
    // open-air but still gets a slab, so it's outdoor WITHOUT being open.
    const courtyard = ROOMS.find((r) => r.id === "courtyard")!;
    expect(courtyard.outdoor).toBe(true);
    expect(courtyard.open).toBeFalsy();
  });

  it("resolves the spawn point to the courtyard, which is outdoor", () => {
    // CasinoScene spawns the player at (0, -54) on floor 0. If that stops
    // landing in the courtyard, the scene's initial environment choice — made
    // once in the constructor — silently starts out wrong.
    const room = roomAt(0, -54, 0);
    expect(room?.id).toBe("courtyard");
    expect(room?.outdoor).toBe(true);
  });
});
