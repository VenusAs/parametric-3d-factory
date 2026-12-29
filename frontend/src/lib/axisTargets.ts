/**
 * The projection of opposite, or even perpendicular, axes can coincide.
 * Spread only the six buttons, keeping the projected stems untouched. Store
 * three positive ends and mirror them so the origin never moves while orbiting.
 * All distances are CSS pixels. Update a caller-owned buffer in the render loop.
 */
export type AxisTarget = { x: number; y: number };
const clearance = 26;
const extent = 36;
const clamp = (n: number) => Math.max(-extent, Math.min(extent, n));

export function spaceAxisTargets(ends: AxisTarget[]) {
  for (let pass = 0; pass < 20; pass++) {
    let settled = true;
    for (let i = 0; i < 3; i++) {
      const a = ends[i];
      if (Math.max(Math.abs(a.x), Math.abs(a.y)) < 13) {
        // Two foreshortened ends on top of the centre in a face-on view.
        a.x = a.x < 0 ? -14 : 14;
        a.y = a.y < 0 ? -14 : 14;
        settled = false;
      }
      for (let j = 0; j < i; j++) {
        const b = ends[j];
        for (let sign = -1; sign <= 1; sign += 2) {
          const dx = a.x - sign * b.x;
          const dy = a.y - sign * b.y;
          const overlap = clearance - Math.max(Math.abs(dx), Math.abs(dy));
          if (overlap <= 0.125) continue;
          settled = false;
          const key = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
          const shift = (a[key] < sign * b[key] ? -1 : 1) * (overlap / 2);
          a[key] = clamp(a[key] + shift);
          b[key] = clamp(b[key] - sign * shift);
        }
      }
    }
    if (settled) return;
  }

  // Degenerate views can pin a pair at the boundary. Pick the nearest free
  // antipodal pair on the perimeter in a fixed amount of time.
  let taken = 0;
  for (const end of ends) {
    let cost = Infinity;
    let slot = 0;
    for (let i = 0; i < fallback.length; i++) {
      if (taken & (1 << (i % 4))) continue;
      const p = fallback[i];
      const distance = (p.x - end.x) ** 2 + (p.y - end.y) ** 2;
      if (distance < cost) {
        slot = i;
        cost = distance;
      }
    }
    taken |= 1 << (slot % 4);
    end.x = fallback[slot].x;
    end.y = fallback[slot].y;
  }
}

const fallback = [
  { x: 35, y: 0 },
  { x: 28, y: 28 },
  { x: 0, y: 35 },
  { x: -28, y: 28 },
  { x: -35, y: 0 },
  { x: -28, y: -28 },
  { x: 0, y: -35 },
  { x: 28, y: -28 },
];
