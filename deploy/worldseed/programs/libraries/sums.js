const fs = require("fs");
const _ = require("lodash");
const { bignumber, create, all, det } = require("mathjs");

const { rows } = JSON.parse(fs.readFileSync("/data/input", "utf8"));
const sums = _(rows).groupBy("k").map((group, k) => `${k}=${_.sumBy(group, "n")}`).join(",");
const exact = create(all, { number: "BigNumber" });
console.log(sums, String(exact.evaluate("5!")), String(exact.evaluate("0.1 + 0.2")), Math.round(Math.abs(det([[4, 3], [6, 3]]))));
