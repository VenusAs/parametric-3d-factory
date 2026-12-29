import { expect, test } from "@playwright/test";
import { spaceAxisTargets } from "../src/lib/axisTargets";

test("all six view targets stay separate, including face-on, edge-on and oblique cameras", () => {
  let smallest = Infinity;
  let largest = 0;
  let orientations = 0;
  for (let pitch = -90; pitch <= 90; pitch += 5) {
    for (let yaw = 0; yaw < 360; yaw += 5) {
      for (const roll of [0, 15, 30, 45, 60, 75]) {
        const rad = Math.PI / 180;
        // Columns of the independent XYZ rotation matrix, projected onto the
        // browser plane in the same X, -Z, Y order as the CAD coordinate system.
        const a = Math.cos(pitch * rad),
          b = Math.sin(pitch * rad);
        const c = Math.cos(yaw * rad),
          d = Math.sin(yaw * rad);
        const e = Math.cos(roll * rad),
          f = Math.sin(roll * rad);
        const ends = [
          { x: c * e, y: -(a * f + b * e * d) },
          { x: -d, y: -b * c },
          { x: -c * f, y: -(a * e - b * f * d) },
        ].map(({ x, y }) => ({ x: x * 36, y: y * 36 }));
        spaceAxisTargets(ends);
        const buttons = ends.concat(ends.map(({ x, y }) => ({ x: -x, y: -y })));
        for (const [i, a] of buttons.entries()) {
          largest = Math.max(largest, Math.abs(a.x), Math.abs(a.y));
          for (let j = 0; j < i; j++) {
            const b = buttons[j];
            // CSS hit rectangles are square even when the visible dot is round.
            smallest = Math.min(smallest, Math.max(Math.abs(a.x - b.x), Math.abs(a.y - b.y)));
          }
        }
        orientations++;
      }
    }
  }
  expect(smallest).toBeGreaterThanOrEqual(25);
  expect(largest + 12.5).toBeLessThanOrEqual(49);
  console.log({ orientations, smallest, largest });
});
