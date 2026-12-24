const { runCLI } = require("jest");

const settings = { _: [], $0: "jest", config: JSON.stringify({ rootDir: __dirname }), runInBand: true, watchman: false, cache: false, silent: true };
runCLI(settings, [__dirname]).then(({ results }) => {
  console.log(`${results.numPassedTests} passed ${results.numFailedTests} failed`);
});
