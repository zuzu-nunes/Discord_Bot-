import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => cleanup());

// jsdom is missing a few browser APIs the app touches during render.
if (!window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

// Canvas 2D in jsdom.
//
// jsdom DEFINES getContext but returns null unless the native `canvas` package
// is installed — so the old `if (!getContext)` guard never fired, and every
// caller got null. Canvas games (Plinko) survived that; the procedural texture
// builders do not, because they use the context immediately and unconditionally
// (see the "all builders are LAZY" note in pbrTextures.ts, which exists solely
// because of this). That made every generated texture — carpet, damask, marble,
// tatami, shoji, scrolls — untestable, including the geometry wrapped around
// them.
//
// This is a no-op recorder, not a rasteriser: it draws nothing and the textures
// come out blank. That's fine and deliberate. What it buys is that a builder can
// be CALLED in a test, so the structure around it — mesh counts, proportions,
// placement, disposal tagging — is checkable. Nothing here can verify what a
// texture LOOKS like; that still needs eyes on a real canvas.
const stub2d = () => {
  const noop = () => {};
  const gradient = { addColorStop: noop };
  return {
    canvas: null as unknown as HTMLCanvasElement,
    // Settable properties. Plain fields, so assignments just stick.
    fillStyle: "", strokeStyle: "", lineWidth: 1, lineCap: "butt", lineJoin: "miter",
    font: "", textAlign: "start", textBaseline: "alphabetic",
    globalAlpha: 1, globalCompositeOperation: "source-over",
    shadowColor: "", shadowBlur: 0, shadowOffsetX: 0, shadowOffsetY: 0,
    miterLimit: 10, imageSmoothingEnabled: true,
    // Path + draw operations.
    beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop,
    quadraticCurveTo: noop, bezierCurveTo: noop, arc: noop, arcTo: noop,
    ellipse: noop, rect: noop, roundRect: noop,
    fill: noop, stroke: noop, clip: noop,
    fillRect: noop, strokeRect: noop, clearRect: noop,
    fillText: noop, strokeText: noop,
    drawImage: noop,
    save: noop, restore: noop,
    translate: noop, rotate: noop, scale: noop, transform: noop, setTransform: noop, resetTransform: noop,
    setLineDash: noop, getLineDash: () => [] as number[],
    createLinearGradient: () => gradient,
    createRadialGradient: () => gradient,
    createConicGradient: () => gradient,
    createPattern: () => null,
    measureText: (t: string) => ({ width: t.length * 8 }),
    // Pixel access. makeNormalMap() reads a height field back out and runs a
    // Sobel over it, so this has to return a correctly-sized buffer or it
    // indexes off the end.
    getImageData: (_x: number, _y: number, w: number, h: number) =>
      ({ data: new Uint8ClampedArray(w * h * 4), width: w, height: h, colorSpace: "srgb" }),
    createImageData: (w: number, h: number) =>
      ({ data: new Uint8ClampedArray(w * h * 4), width: w, height: h, colorSpace: "srgb" }),
    putImageData: noop,
  };
};
HTMLCanvasElement.prototype.getContext = vi.fn((kind: string) =>
  kind === "2d" ? stub2d() : null,
) as unknown as typeof HTMLCanvasElement.prototype.getContext;

if (!window.scrollTo) {
  window.scrollTo = (() => {}) as typeof window.scrollTo;
}

// ResizeObserver: jsdom has none, and any component that measures itself to size
// a canvas (e.g. the Custom Wheel) throws on mount without it. jsdom reports
// every element as 0x0 anyway, so a no-op that never fires the callback is an
// honest stand-in — layout-dependent sizing isn't testable here either way.
if (!("ResizeObserver" in globalThis)) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = ResizeObserverStub;
}
