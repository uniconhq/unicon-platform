import { readFileSync } from "node:fs";
import { expect } from "chai";

const given: number = Number(readFileSync("/data/input", "utf8"));
const checks: (() => void)[] = [
  () => expect(given ** 2).to.equal(49),
  () => expect(given).to.be.above(6),
  () => expect(given % 2).to.equal(0),
];
let failed = 0;
for (const check of checks) {
  try {
    check();
  } catch {
    failed += 1;
  }
}
console.log(`${checks.length - failed} passed ${failed} failed`);
