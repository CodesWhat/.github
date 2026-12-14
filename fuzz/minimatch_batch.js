// Reads one JSON array of [pattern, name] pairs per line on stdin and writes
// one JSON array per line to stdout with true, false, or null when minimatch
// throws. Default options, matching actions/download-artifact.
"use strict";

const readline = require("node:readline");
const { minimatch } = require("minimatch");

const lines = readline.createInterface({ input: process.stdin });

lines.on("line", (line) => {
  const pairs = JSON.parse(line);
  const results = pairs.map(([pattern, name]) => {
    try {
      return minimatch(name, pattern);
    } catch (error) {
      return null;
    }
  });
  process.stdout.write(JSON.stringify(results) + "\n");
});
