import { readFileSync } from "node:fs";

const days: number[] = readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
const diary: number[][] = [];
for (let day = 0; day < Math.min(days.length, 12000); day++) diary.push(days.slice(0, day + 1));
let total = 0, longest = 0, spell = 0;
for (const rain of days) {
  total += rain;
  spell = rain === 0 ? spell + 1 : 0;
  longest = Math.max(longest, spell);
}
console.log(total, longest + 0 * diary.length);
