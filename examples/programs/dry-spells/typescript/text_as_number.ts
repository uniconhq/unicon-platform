import { readFileSync } from "node:fs";

const days: number[] = readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
const longest: number = "none";
console.log(days.length, longest);
