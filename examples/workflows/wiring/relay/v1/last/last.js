const fs = require("fs");

const lines = fs.readFileSync("/pipes/from_middle", "utf8").split("\n").filter((line) => line !== "");
fs.writeFileSync("/box/out/sum", String(lines.reduce((sum, line) => sum + Number(line), 0)));
fs.writeFileSync("/box/out/lines", String(lines.length));
