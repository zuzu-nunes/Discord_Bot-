import * as THREE from "three";
import { ENGAWA_TILE, STONE_TILE, engawaMaterial, stoneMaterial, surfacePlane } from "../animeInteriors";
import { applyPbrRelief, loadPbrMaterial } from "../pbrTextures";
import { isAnime } from "../worldStyle";
import { buildPlants, buildWallArt } from "./art";
import { buildBank } from "./bank";
import { BathroomHandles, buildRestrooms } from "./bathrooms";
import { buildCourtyard } from "./courtyard";
import { buildDanceClub } from "./danceclub";
import { buildBar, buildDiner, buildKitchen } from "./dining";
import { buildFloorFill, buildTopFloor, buildUpperDecor, buildWallDecor } from "./floors";
import { DARK_WOOD, WOOD } from "./materials";
import { buildSlotBanks, buildUpperRopedPits, buildVipPit } from "./pit";
import { buildRoamerSeats } from "./props";
import { buildRooftop } from "./rooftop";
import { buildAmbiance, buildSafety } from "./safety";
import { buildCashier, buildSkyBar } from "./skylounge";
import { buildCrosswalks, buildFillerFacades, buildIntersectionSignals, buildRoadSigns, buildStreet } from "./street";
import { StripDoorHandle, buildStrip, stripAutoDoor } from "./strip";
import { AddCollider, AddPlatform, AlarmHandles } from "./types";
import { buildCirculationSignage, buildRooftopWayfinding, buildWayfinding } from "./wayfinding";
import { buildWing } from "./wing";

/** Handles the scene needs to run the fire-alarm system: every strobe lens mesh
 *  (flashed while the alarm sounds) and the floor position of every pull station
 *  (so the player can walk up and trigger it). */

export function buildDecor(scene: THREE.Scene, addCollider: AddCollider, addPlatform: AddPlatform): { alarm: AlarmHandles; bathrooms: BathroomHandles; stripDoors: StripDoorHandle[] } {
  // Give the shared wood materials real grain relief (normal + roughness) from
  // the CC0 wood set — every stool, chair, rail and back-bar benefits at once.
  applyPbrRelief(WOOD, "wood", 3);
  applyPbrRelief(DARK_WOOD, "wood", 3);
  buildBar(scene, addCollider);
  buildDiner(scene, addCollider);
  buildKitchen(scene, addCollider);
  const bathrooms = buildRestrooms(scene, addCollider);
  buildVipPit(scene);
  buildUpperRopedPits(scene);
  buildSlotBanks(scene, addCollider);
  buildWallArt(scene);
  buildPlants(scene);
  const alarm = buildSafety(scene);
  buildWing(scene, addCollider);
  buildCashier(scene, addCollider);
  buildWayfinding(scene);
  buildRooftopWayfinding(scene);
  buildCirculationSignage(scene);
  buildSkyBar(scene, addCollider);
  buildUpperDecor(scene, addCollider);
  buildTopFloor(scene, addCollider);
  buildRooftop(scene, addCollider);
  buildFloorFill(scene, addCollider);
  buildDanceClub(scene, addCollider);
  buildWallDecor(scene, addCollider);
  buildCourtyard(scene, addCollider);
  const stripDoors: StripDoorHandle[] = [];
  buildBank(scene, addCollider, -55, -109); // relocated to the SW boulevard corner, fronting the street
  // The bank's entrance maps to world (-55,-99) facing +z (the boulevard) after its
  // group's turn — geometrically a strip storefront door, so give it the same auto
  // sliding glass doors (world-space group; it slides along world x).
  { const wd = new THREE.Group(); scene.add(wd); stripAutoDoor(wd, stripDoors, -55, 4, -99, 7); }
  // Main casino front entrance — sliding glass autodoor (faces -z toward the courtyard;
  // the building wall already provides the lintel/jambs, so no extra frame).
  { const wd = new THREE.Group(); scene.add(wd); stripAutoDoor(wd, stripDoors, 0, 6, -36, 9, 0, -1, false); }
  buildStreet(scene, addCollider);
  buildRoamerSeats(scene, addCollider);
  buildIntersectionSignals(scene);
  buildCrosswalks(scene);
  buildRoadSigns(scene, addCollider);
  buildFillerFacades(scene, addCollider);
  buildStrip(scene, addCollider, addPlatform, bathrooms, stripDoors);
  buildLobbyFloors(scene);
  buildAmbiance(scene);
  return { alarm, bathrooms, stripDoors };
}

/** Polished marble walkways in the lobby/atrium (over the carpet) — the grand,
 *  Vegas-lobby look where guests enter and at the foot of the grand stair/lift. */

/** Polished marble walkways in the lobby/atrium (over the carpet) — the grand,
 *  Vegas-lobby look where guests enter and at the foot of the grand stair/lift. */
export function buildLobbyFloors(scene: THREE.Scene): void {
  const spots = [
    { x0: -28, x1: 28, z0: -36, z1: -22, kind: "entry" as const },  // entrance lobby
    { x0: 28, x1: 44, z0: 16, z1: 36, kind: "stair" as const },     // atrium (foot of the stairs/lift)
  ];
  const anime = isAnime();
  for (const s of spots) {
    const w = s.x1 - s.x0, d = s.z1 - s.z0;
    let floor: THREE.Mesh;
    if (anime) {
      // These two patches are the reason the ground floor kept reading as Vegas
      // after the tatami went down: they're laid OVER the building's floor, so
      // building.ts's style-aware floor selector never sees them, and they sit
      // exactly where a player arrives and where they head for the stairs.
      //
      // Stone at the door, boards at the stair — the real Japanese division of a
      // floor. You arrive on the paved approach and step up onto timber. Both
      // are surfaces the tatami mustn't be, so this isn't just a recolour: it's
      // the same transition the vegas lobby was making with marble-over-carpet.
      floor = surfacePlane(w, d, s.kind === "entry" ? STONE_TILE : ENGAWA_TILE,
        s.kind === "entry" ? stoneMaterial() : engawaMaterial());
    } else {
      // Real CC0 marble PBR set (falls back to procedural-grey if assets absent).
      const mat = loadPbrMaterial("marble", { repeat: [w / 3, d / 3], roughness: 0.85, envMapIntensity: 0.4, fallbackColor: 0xcdc7bd });
      floor = new THREE.Mesh(new THREE.PlaneGeometry(w, d), mat);
      floor.rotation.x = -Math.PI / 2;
      floor.receiveShadow = true;
    }
    floor.position.set((s.x0 + s.x1) / 2, 0.03, (s.z0 + s.z1) / 2); // just above the carpet
    scene.add(floor);
  }
}
