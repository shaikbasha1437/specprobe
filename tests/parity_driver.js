// Runs docs/specprobe.js on spec files and prints the results as JSON (used by test_demo.py).
const fs = require('fs');
const path = require('path');
const S = require(path.join(__dirname, '..', 'docs', 'specprobe.js'));

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = { runs: [], parse: [], rng: [] };
for (const run of job.runs || []) {
  const entry = {};
  try {
    const doc = S.loadSpecText(fs.readFileSync(run.file, 'utf8'));
    const result = S.generate(doc, run.opts || {});
    const lint = S.lintDocument(doc);
    Object.assign(entry, {
      files: result.files, counts: result.counts, skipped: result.skipped, lint,
      text: S.renderLintText(doc, lint), coverage_text: S.renderLintText(doc, lint, true), markdown: S.renderLintMarkdown(doc, lint),
    });
  } catch (e) {
    entry.error = e instanceof S.SpecError ? e.message : 'UNEXPECTED ' + e.stack;
  }
  out.runs.push(entry);
}
for (const text of job.parse || []) {
  try { out.parse.push({ ok: S.parseText(text) }); } catch (e) { out.parse.push({ error: true }); }
}
for (const seed of job.rng || []) {
  const r = new S.Rng(seed);
  out.rng.push({ hash: S.fnv1a(seed), values: [r.u32(), r.u32(), r.u32(), r.between(-5, 5), r.below(7)] });
}
process.stdout.write(JSON.stringify(out));
