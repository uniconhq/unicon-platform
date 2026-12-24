const [amount, , ...coins] = require('fs').readFileSync('/data/input', 'utf8').split(/\s+/).filter(Boolean).map(Number);
const best = Array(amount + 1).fill(Infinity);
best[0] = 0;
for (let i = 1; i <= amount; i++) for (const c of coins) if (c <= i) best[i] = Math.min(best[i], best[i - c] + 1);
console.log(best[amount] === Infinity ? -1 : best[amount]);
