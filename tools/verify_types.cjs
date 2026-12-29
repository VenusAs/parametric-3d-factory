// Audit the CAD client only. Parse actual TypeScript nodes so descriptions,
// prompts, JSX text, and identifiers containing "any" never become findings.
const { createRequire } = require("node:module");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const base = path.resolve(__dirname, "../frontend");
const ts = createRequire(path.join(base, "package.json"))("typescript");
const config = ts.readConfigFile(path.join(base, "tsconfig.json"), ts.sys.readFile);
if (config.error || config.config?.compilerOptions?.strict !== true)
  throw new Error("The CAD TypeScript configuration must enable strict mode");
const files = ts.sys
  .readDirectory(base, [".ts", ".tsx", ".mts", ".cts"], ["node_modules", ".next", "test-results", "playwright-report"])
  .filter((file) => path.relative(base, file) !== "next-env.d.ts")
  .sort();
const report = {
  files: files.length,
  version: ts.version,
  strict: true,
  sources: {},
  explicitAny: [],
  suppressedChecks: [],
};
for (const file of files) {
  const name = path.relative(base, file).split(path.sep).join("/");
  const text = readFileSync(file, "utf8");
  const tree = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  if (tree.parseDiagnostics.length) throw new Error("Cannot parse " + name);
  const area = name.includes("/") ? name.split("/")[0] : "config";
  report.sources[area] = (report.sources[area] ?? 0) + 1;
  const seen = new Set();
  function position(offset) {
    const { line, character } = tree.getLineAndCharacterOfPosition(offset);
    return name + ":" + (line + 1) + ":" + (character + 1);
  }
  function comments(ranges) {
    for (const { pos, end } of ranges ?? []) {
      if (seen.has(pos)) continue;
      seen.add(pos);
      if (/@ts-(?:nocheck|ignore|expect-error)\b/i.test(text.slice(pos, end)))
        report.suppressedChecks.push(position(pos));
    }
  }
  function visit(node) {
    if (node.kind === ts.SyntaxKind.AnyKeyword)
      report.explicitAny.push(position(node.getStart(tree)));
    comments(ts.getLeadingCommentRanges(text, node.getFullStart()));
    comments(ts.getTrailingCommentRanges(text, node.end));
    ts.forEachChild(node, visit);
  }
  visit(tree);
}
if (!report.sources.src || !report.sources.tests)
  throw new Error("Missing CAD application or test files");
console.log(JSON.stringify(report, null, 2));
if (report.explicitAny.length || report.suppressedChecks.length) process.exitCode = 1;
