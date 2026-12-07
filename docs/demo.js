/* Browser demo: generates the pytest files and the spec-gap report locally with specprobe.js. */
(function () {
  'use strict';
  const S = window.SpecProbe;
  const $ = (id) => document.getElementById(id);
  let current = null; // { files, order }
  let selected = null;
  let lastSignature = null;

  function status(message, isError) {
    const s = $('status');
    s.textContent = message;
    s.className = 'status' + (isError ? ' error' : '');
  }
  function el(tag, props, children) {
    const node = document.createElement(tag);
    if (props) for (const k of Object.keys(props)) {
      if (k === 'class') node.className = props[k];
      else if (k === 'text') node.textContent = props[k];
      else node.setAttribute(k, props[k]);
    }
    for (const child of children || []) node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    return node;
  }

  // ----- a small zip writer (stored, no compression) -----
  const CRC = (function () {
    const table = [];
    for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; table.push(c >>> 0); }
    return (bytes) => { let c = 0xffffffff; for (const b of bytes) c = table[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  })();
  function makeZip(files) {
    const enc = new TextEncoder();
    const parts = [], central = [];
    let offset = 0;
    const u16 = (n) => [n & 255, (n >>> 8) & 255];
    const u32 = (n) => [n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255];
    for (const name of Object.keys(files)) {
      const nameBytes = enc.encode(name), data = enc.encode(files[name]), crc = CRC(data);
      const header = [0x50, 0x4b, 3, 4, 20, 0, 0, 8, 0, 0, 0, 0, 0x21, 0, ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(nameBytes.length), 0, 0];
      parts.push(new Uint8Array(header), nameBytes, data);
      central.push(new Uint8Array([0x50, 0x4b, 1, 2, 20, 0, 20, 0, 0, 8, 0, 0, 0, 0, 0x21, 0, ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(nameBytes.length), 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ...u32(offset)]), nameBytes);
      offset += header.length + nameBytes.length + data.length;
    }
    const size = central.reduce((n, p) => n + p.length, 0);
    const count = Object.keys(files).length;
    const end = new Uint8Array([0x50, 0x4b, 5, 6, 0, 0, 0, 0, ...u16(count), ...u16(count), ...u32(size), ...u32(offset), 0, 0]);
    return new Blob(parts.concat(central, [end]), { type: 'application/zip' });
  }

  function options() {
    const seed = parseInt($('seed').value, 10);
    return {
      seed: isNaN(seed) ? 0 : seed,
      client: $('client').value,
      authChecks: $('auth-checks').checked,
      destructive: $('destructive').value.split(',').map((m) => m.trim()).filter((m) => m),
    };
  }

  function renderSummary(result, doc) {
    const c = result.counts;
    const box = $('summary');
    box.textContent = '';
    const cards = [
      [c.tests, 'tests in ' + Object.keys(result.files).filter((n) => n.startsWith('test_')).length + ' files'],
      [c.happy, 'happy-path'], [c.negative, 'negative'], [c.auth, 'auth checks'], [c.destructive, 'marked destructive'],
    ];
    for (const [n, label] of cards) box.appendChild(el('div', { class: 'card' }, [el('b', { text: String(n) }), el('span', { text: label })]));
    if (result.skipped.length) {
      box.appendChild(el('div', { class: 'card' }, [el('b', { text: String(result.skipped.length) }),
        el('span', { text: 'operations skipped: ' + result.skipped.map((s) => s.operation).join(', ') })]));
    }
  }

  function renderGaps(doc) {
    const report = S.lintDocument(doc);
    const cov = $('gap-coverage');
    cov.textContent = '';
    const grid = el('div', { class: 'cov' });
    const rows = [
      ['operations with an operationId', report.coverage.with_operation_id, report.coverage.operations],
      ['operations with a tag', report.coverage.with_tag, report.coverage.operations],
      ['request bodies with an example', report.coverage.with_request_example, report.coverage.with_request_body],
      ['operations with a 2xx body that has a schema', report.coverage.with_success_schema, report.coverage.with_success_body],
      ['operations with a documented 4xx or default response', report.coverage.with_error_response, report.coverage.operations],
    ];
    for (const [label, n, of] of rows) {
      const bar = el('div', { class: 'bar' }, [el('i')]);
      bar.firstChild.style.width = (of ? (100 * n) / of : 0).toFixed(1) + '%';
      grid.appendChild(el('div', null, [el('strong', { text: n + '/' + of }), ' ' + label, bar]));
    }
    cov.appendChild(grid);
    const body = $('gap-table').querySelector('tbody');
    body.textContent = '';
    for (const f of report.findings) {
      body.appendChild(el('tr', null, [
        el('td', null, [el('span', { class: 'sev ' + f.severity, text: f.severity })]),
        el('td', null, [el('code', { text: f.code })]), el('td', null, [el('code', { text: f.where })]), el('td', { text: f.message }),
      ]));
    }
    $('gap-empty').hidden = report.findings.length > 0;
    $('gap-table').hidden = report.findings.length === 0;
  }

  function showFile(name) {
    selected = name;
    $('file-view').textContent = current.files[name];
    for (const b of $('file-list').querySelectorAll('button')) b.setAttribute('aria-current', b.dataset.name === name ? 'true' : 'false');
  }

  function renderFiles() {
    const list = $('file-list');
    list.textContent = '';
    const names = Object.keys(current.files);
    const order = names.filter((n) => n.startsWith('test_')).concat(names.filter((n) => !n.startsWith('test_')));
    for (const name of order) {
      const b = el('button', { type: 'button', 'data-name': name, text: name });
      b.addEventListener('click', () => showFile(name));
      list.appendChild(el('li', null, [b]));
    }
    showFile(selected && current.files[selected] !== undefined ? selected : order[0]);
  }

  function run() {
    const text = $('spec').value;
    if (!text.trim()) { $('results').hidden = true; lastSignature = null; status('Paste a spec or load the sample to begin.'); return; }
    try {
      const doc = S.loadSpecText(text);
      const result = S.generate(doc, options());
      if (result.counts.tests === 0) throw new S.SpecError('the spec has no operations to test');
      const signature = JSON.stringify([result.files, result.counts, result.skipped, S.lintDocument(doc)]);
      if (signature !== lastSignature) {
        // rebuild the page only when something changed, so a click is never lost to a redraw
        lastSignature = signature;
        current = result;
        renderSummary(result, doc);
        renderFiles();
        renderGaps(doc);
      }
      $('results').hidden = false;
      status('Generated ' + result.counts.tests + ' tests locally from ' + (doc.info && doc.info.title ? doc.info.title : 'the spec') + '.');
    } catch (e) {
      $('results').hidden = true;
      lastSignature = null;
      status(e instanceof S.SpecError ? e.message : 'Could not read the spec: ' + e.message, true);
    }
  }

  function selectTab(which) {
    const files = which === 'files';
    $('tab-files').setAttribute('aria-selected', files ? 'true' : 'false');
    $('tab-gaps').setAttribute('aria-selected', files ? 'false' : 'true');
    $('pane-files').hidden = !files;
    $('pane-gaps').hidden = files;
  }

  $('load-sample').addEventListener('click', () => { $('spec').value = S.sampleText; run(); });
  $('clear-all').addEventListener('click', () => { $('spec').value = ''; run(); });
  $('file-input').addEventListener('change', (ev) => {
    const file = ev.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => { $('spec').value = String(reader.result); run(); };
    reader.readAsText(file);
    ev.target.value = '';
  });
  let timer = null;
  $('spec').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 300); });
  for (const id of ['seed', 'client', 'auth-checks', 'destructive']) $(id).addEventListener('change', run);
  $('tab-files').addEventListener('click', () => selectTab('files'));
  $('tab-gaps').addEventListener('click', () => selectTab('gaps'));
  $('download-zip').addEventListener('click', () => {
    if (!current) return;
    const url = URL.createObjectURL(makeZip(current.files));
    const a = el('a', { href: url, download: 'api_tests.zip' });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $('copy-file').addEventListener('click', () => {
    if (!current || !selected) return;
    if (navigator.clipboard) navigator.clipboard.writeText(current.files[selected]).then(() => status('Copied ' + selected + '.'), () => status('Copy is not available here.', true));
    else status('Copy is not available here.', true);
  });
  status('Paste a spec or load the sample to begin.');
})();
