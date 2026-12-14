"use strict";

const fs = require("node:fs");
const path = require("node:path");

const out = path.join(__dirname, "dist");
fs.mkdirSync(out, { recursive: true });
fs.copyFileSync(path.join(__dirname, "index.js"), path.join(out, "index.js"));
