import { readFileSync } from "fs";

const [, ...towns] = readFileSync("/data/input", "utf8").trim().split(/\s+/).map(BigInt);

function isSquare(stones: bigint): boolean {
  let low = BigInt(0);
  let high = BigInt(2000000000);
  while (low < high) {
    const middle = (low + high + BigInt(1)) / BigInt(2);
    if (middle * middle <= stones) low = middle;
    else high = middle - BigInt(1);
  }
  return low * low === stones;
}

console.log(towns.map((stones) => (isSquare(stones) ? "yes" : "no")).join("\n"));
