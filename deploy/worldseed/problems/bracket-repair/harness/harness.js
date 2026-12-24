// Calls the contestant's fewestBrackets on the first line; the second has the right
// answer. Their file may have any name.
const fs = require("fs");
const path = require("path");

const theirs = fs.readdirSync(__dirname).find((name) => name.endsWith(".js") && name !== "harness.js");
const [row, right] = fs.readFileSync("/data/input", "utf8").trim().split("\n");
const { fewestBrackets } = require(path.join(__dirname, theirs));
const good = fewestBrackets(row) === Number(right);
fs.writeFileSync("/box/out/verdict", good ? "accepted\n" : "wrong_answer\n");
fs.writeFileSync("/box/out/score", good ? "1\n" : "0\n");
