const given = Number(require("fs").readFileSync("/data/input", "utf8"));

test("squares", () => expect(given ** 2).toBe(49));
test("is above six", () => expect(given).toBeGreaterThan(6));
test("is even", () => expect(given % 2).toBe(0));
