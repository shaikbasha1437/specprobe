/* specprobe in the browser: the same generator as the Python package, ported line by line.
 * tests/test_demo.py checks that both produce identical files and reports.
 * Needs js-yaml (vendor/js-yaml.min.js) and the generated docs/data.js. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('./vendor/js-yaml.min.js'), require('./data.js'));
  else root.SpecProbe = factory(root.jsyaml, root.SPECPROBE_DATA);
})(typeof self !== 'undefined' ? self : this, function (jsyaml, DATA) {
  'use strict';

  class SpecError extends Error {}

  // ---------- helpers ----------
  const isObj = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);
  const isNum = (x) => typeof x === 'number' && isFinite(x);
  const has = (o, k) => isObj(o) && Object.prototype.hasOwnProperty.call(o, k);
  const clone = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));
  const slug = (t) => {
    const out = String(t).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
    return out || 'x';
  };
  const trunc = (x) => Math.trunc(x);

  // ---------- rng ----------
  function fnv1a(text) {
    let h = 0x811c9dc5;
    const bytes = new TextEncoder().encode(text);
    for (const b of bytes) {
      h = (h ^ b) >>> 0;
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h >>> 0;
  }
  class Rng {
    constructor(seedText) { this.state = fnv1a(seedText); }
    u32() {
      this.state = (this.state + 0x6d2b79f5) >>> 0;
      let t = this.state;
      t = Math.imul(t ^ (t >>> 15), t | 1) >>> 0;
      t = (t ^ ((t + (Math.imul(t ^ (t >>> 7), t | 61) >>> 0)) >>> 0)) >>> 0;
      return (t ^ (t >>> 14)) >>> 0;
    }
    below(n) { return this.u32() % n; }
    between(lo, hi) {
      const span = Math.min(hi - lo + 1, 2147483648);
      if (span < 1) return lo;
      return lo + (this.u32() % span);
    }
    pick(items) { return items[this.u32() % items.length]; }
  }

  // ---------- reading ----------
  function parseText(text) {
    const stripped = text.replace(/^[\ufeff \t\r\n]+/, '');
    if (stripped.startsWith('{')) {
      try { return JSON.parse(stripped); } catch (e) { /* fall through to YAML */ }
    }
    try { return jsyaml.load(stripped, { schema: jsyaml.CORE_SCHEMA }); }
    catch (e) { throw new SpecError('the document is neither valid JSON nor valid YAML: ' + e.message); }
  }
  function checkDocument(doc) {
    if (!isObj(doc)) throw new SpecError('the document is not an OpenAPI object');
    if (has(doc, 'swagger') && !has(doc, 'openapi')) {
      throw new SpecError('this is a Swagger 2.0 document; specprobe reads OpenAPI 3.0 and 3.1 (convert it first, for example with swagger-converter)');
    }
    const v = doc.openapi;
    if (typeof v !== 'string' || !/^3\.[01](\.\d+)?/.test(v)) {
      throw new SpecError('unsupported or missing "openapi" version: ' + JSON.stringify(v) + ' (need 3.0.x or 3.1.x)');
    }
    if (!isObj(doc.paths)) throw new SpecError('the document has no "paths" object');
    return doc;
  }
  const loadSpecText = (text) => checkDocument(parseText(text));

  // ---------- model ----------
  const METHODS = ['get', 'post', 'put', 'patch', 'delete'];
  const JSON_TYPE = /^application\/([a-z0-9.+-]+\+)?json(;.*)?$/i;
  const FORM_TYPE = 'application/x-www-form-urlencoded';

  function refTarget(doc, ref) {
    if (!ref.startsWith('#')) throw new SpecError('only local $ref values are supported, found ' + JSON.stringify(ref));
    const pointer = ref.slice(1);
    if (pointer === '' || pointer === '/') return doc;
    if (!pointer.startsWith('/')) throw new SpecError('unsupported $ref ' + JSON.stringify(ref));
    let node = doc;
    for (const raw of pointer.slice(1).split('/')) {
      let part = raw.replace(/%([0-9A-Fa-f]{2})/g, (m, h) => String.fromCharCode(parseInt(h, 16)));
      part = part.split('~1').join('/').split('~0').join('~');
      if (isObj(node) && has(node, part)) node = node[part];
      else if (Array.isArray(node) && /^[0-9]+$/.test(part) && Number(part) < node.length) node = node[Number(part)];
      else throw new SpecError('$ref ' + JSON.stringify(ref) + ' does not point to anything in the document');
    }
    return node;
  }
  function deref(doc, node) {
    for (let i = 0; i < 30; i++) {
      if (isObj(node) && typeof node.$ref === 'string') node = refTarget(doc, node.$ref);
      else return node;
    }
    throw new SpecError('a $ref chain is circular or too long');
  }
  function mergeSchemas(a, b) {
    const out = Object.assign({}, a);
    for (const key of Object.keys(b)) {
      const value = b[key];
      if (key === 'properties' && isObj(value)) {
        const props = Object.assign({}, out.properties || {});
        for (const pk of Object.keys(value)) if (!has(props, pk)) props[pk] = value[pk];
        out.properties = props;
      } else if (key === 'required' && Array.isArray(value)) {
        const req = Array.isArray(out.required) ? out.required.slice() : [];
        for (const item of value) if (!req.includes(item)) req.push(item);
        out.required = req;
      } else if (!has(out, key)) out[key] = value;
    }
    return out;
  }
  function flatten(doc, schema, depth) {
    depth = depth || 0;
    if (depth > 20) throw new SpecError('a schema is nested or composed too deeply (circular allOf?)');
    const s = deref(doc, schema);
    if (!isObj(s)) return {};
    for (const key of ['allOf', 'oneOf', 'anyOf']) {
      const parts = s[key];
      if (Array.isArray(parts) && parts.length) {
        let base = {};
        for (const k of Object.keys(s)) if (k !== 'allOf' && k !== 'oneOf' && k !== 'anyOf') base[k] = s[k];
        const chosen = key === 'allOf' ? parts : parts.slice(0, 1);
        for (const part of chosen) base = mergeSchemas(base, flatten(doc, part, depth + 1));
        return base;
      }
    }
    return s;
  }
  function schemaType(s) {
    let t = s.type;
    if (Array.isArray(t)) t = t.find((x) => x !== 'null');
    if (typeof t === 'string') return t;
    if (has(s, 'properties')) return 'object';
    if (has(s, 'items')) return 'array';
    return null;
  }
  function effectiveSecurity(doc, op) {
    const sec = has(op, 'security') ? op.security : doc.security;
    return Array.isArray(sec) ? sec : [];
  }
  function requiresAuth(security) {
    if (!security.length) return false;
    return security.every((req) => isObj(req) && Object.keys(req).length > 0);
  }
  function exampleOf(doc, media) {
    if (has(media, 'example')) return [true, media.example];
    if (isObj(media.examples)) {
      for (const k of Object.keys(media.examples)) {
        const item = deref(doc, media.examples[k]);
        if (isObj(item) && has(item, 'value')) return [true, item.value];
      }
    }
    return [false, null];
  }
  function paramExample(doc, p) {
    const found = exampleOf(doc, p);
    if (found[0]) return found;
    const schema = flatten(doc, p.schema);
    if (has(schema, 'example')) return [true, schema.example];
    if (Array.isArray(schema.examples) && schema.examples.length) return [true, schema.examples[0]];
    return [false, null];
  }
  function parametersOf(doc, pathItem, op) {
    const merged = new Map();
    for (const source of [pathItem.parameters, op.parameters]) {
      if (!Array.isArray(source)) continue;
      for (const raw of source) {
        const p = deref(doc, raw);
        if (!isObj(p) || typeof p.name !== 'string') continue;
        const where = p.in;
        if (!['path', 'query', 'header', 'cookie'].includes(where)) continue;
        const [hasExample, example] = paramExample(doc, p);
        merged.set(where + ':' + p.name, {
          name: p.name, in: where, required: !!p.required || where === 'path',
          schema: isObj(p.schema) ? p.schema : {}, has_example: hasExample, example: example,
          has_default: has(flatten(doc, p.schema), 'default'),
        });
      }
    }
    return Array.from(merged.values());
  }
  function bodyOf(doc, op) {
    const rb = deref(doc, op.requestBody);
    if (!isObj(rb) || !isObj(rb.content)) return null;
    const content = rb.content;
    const keys = Object.keys(content);
    let chosen = keys.find((k) => JSON_TYPE.test(k));
    if (chosen === undefined && has(content, FORM_TYPE)) chosen = FORM_TYPE;
    const supported = chosen !== undefined;
    if (chosen === undefined) {
      chosen = keys[0];
      if (chosen === undefined) return null;
    }
    let media = deref(doc, content[chosen]);
    media = isObj(media) ? media : {};
    let [hasExample, example] = exampleOf(doc, media);
    const schema = isObj(media.schema) ? media.schema : {};
    if (!hasExample) {
      const flat = flatten(doc, schema);
      if (has(flat, 'example')) { hasExample = true; example = flat.example; }
    }
    return {
      content_type: chosen,
      kind: JSON_TYPE.test(chosen) ? 'json' : (chosen === FORM_TYPE ? 'form' : 'other'),
      supported, schema, required: !!rb.required, has_example: hasExample, example,
    };
  }
  function responsesOf(doc, op) {
    const out = {};
    if (!isObj(op.responses)) return out;
    const codes = Object.keys(op.responses).sort();
    for (const code of codes) {
      let resp = deref(doc, op.responses[code]);
      resp = isObj(resp) ? resp : {};
      const content = isObj(resp.content) ? resp.content : {};
      const key = Object.keys(content).find((k) => JSON_TYPE.test(k));
      let media = key !== undefined ? deref(doc, content[key]) : {};
      media = isObj(media) ? media : {};
      let [hasExample] = exampleOf(doc, media);
      const schema = isObj(media.schema) ? media.schema : null;
      if (schema !== null && !hasExample && has(flatten(doc, schema), 'example')) hasExample = true;
      out[String(code)] = {
        code: String(code), has_content: Object.keys(content).length > 0, json: key !== undefined,
        schema, has_example: hasExample,
      };
    }
    return out;
  }
  function collectOperations(doc) {
    const ops = [];
    for (const path of Object.keys(doc.paths)) {
      const item = deref(doc, doc.paths[path]);
      if (!isObj(item) || !String(path).startsWith('/')) continue;
      for (const method of METHODS) {
        const op = item[method];
        if (!isObj(op)) continue;
        const tag = Array.isArray(op.tags) && op.tags.length && typeof op.tags[0] === 'string' ? op.tags[0] : null;
        const security = effectiveSecurity(doc, op);
        ops.push({
          method: method.toUpperCase(), path: String(path), tag,
          operation_id: typeof op.operationId === 'string' ? op.operationId : null,
          parameters: parametersOf(doc, item, op), body: bodyOf(doc, op), responses: responsesOf(doc, op),
          security, requires_auth: requiresAuth(security), deprecated: !!op.deprecated,
        });
      }
    }
    return ops;
  }
  const opLabel = (op) => op.method + ' ' + op.path;
  function opName(op) {
    if (op.operation_id) return slug(op.operation_id.replace(/([a-z0-9])([A-Z])/g, '$1_$2'));
    const parts = op.path.split('/').filter((p) => p);
    const words = parts.map((part) => {
      const m = /^\{(.*)\}$/.exec(part);
      return m ? 'by_' + slug(m[1]) : slug(part);
    });
    return words.length ? slug(op.method.toLowerCase() + '_' + words.join('_')) : op.method.toLowerCase() + '_root';
  }

  // ---------- values ----------
  const WORDS = ['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf', 'hotel', 'india', 'juliet', 'kilo', 'lima'];
  const MAX_DEPTH = 4;
  const CYCLE = {}; // returned for a $ref that is already being expanded
  const pad2 = (n) => String(n).padStart(2, '0');
  function hex(rng, digits) {
    let out = '';
    while (out.length < digits) out += rng.u32().toString(16).padStart(8, '0');
    return out.slice(0, digits);
  }
  function stringForFormat(fmt, rng) {
    if (fmt === 'date-time') {
      const month = rng.between(1, 12), day = rng.between(1, 28), hour = rng.between(0, 23);
      return '2026-' + pad2(month) + '-' + pad2(day) + 'T' + pad2(hour) + ':00:00Z';
    }
    if (fmt === 'date') { const m = rng.between(1, 12), d = rng.between(1, 28); return '2026-' + pad2(m) + '-' + pad2(d); }
    if (fmt === 'time') return pad2(rng.between(0, 23)) + ':00:00';
    if (fmt === 'email') { const w = rng.pick(WORDS); return w + rng.between(1, 99) + '@example.com'; }
    if (fmt === 'uuid') {
      const h = hex(rng, 32);
      return h.slice(0, 8) + '-' + h.slice(8, 12) + '-4' + h.slice(13, 16) + '-8' + h.slice(17, 20) + '-' + h.slice(20, 32);
    }
    if (fmt === 'uri' || fmt === 'url' || fmt === 'iri') return 'https://example.com/' + rng.pick(WORDS);
    if (fmt === 'hostname') return rng.pick(WORDS) + '.example.com';
    if (fmt === 'ipv4') return '192.0.2.' + rng.between(1, 254);
    if (fmt === 'ipv6') return '2001:db8::' + rng.between(1, 255).toString(16);
    if (fmt === 'byte') return 'c3BlY3Byb2Jl';
    return null;
  }
  function patternAtoms(pattern) {
    const atoms = [];
    let i = 0;
    const n = pattern.length;
    const digits = '0123456789'.split('');
    const word = 'abcdefghijklmnopqrstuvwxyz0123456789_'.split('');
    while (i < n) {
      const c = pattern[i];
      let atom;
      if (c === '^' || c === '$') { i += 1; continue; }
      if (c === '(' || c === ')' || c === '|') return null;
      if (c === '[') {
        const j = pattern.indexOf(']', i + 2);
        if (j < 0) return null;
        const body = pattern.slice(i + 1, j);
        if (body.startsWith('^')) return null;
        const choices = [];
        let k = 0;
        while (k < body.length) {
          if (k + 2 < body.length && body[k + 1] === '-') {
            const lo = body.charCodeAt(k), hi = body.charCodeAt(k + 2);
            if (hi < lo || hi - lo > 200) return null;
            for (let x = lo; x <= hi; x++) choices.push(String.fromCharCode(x));
            k += 3;
          } else if (body[k] === '\\' && k + 1 < body.length) {
            const esc = body[k + 1];
            if (esc === 'd') choices.push(...digits); else if (esc === 'w') choices.push(...word); else choices.push(esc);
            k += 2;
          } else { choices.push(body[k]); k += 1; }
        }
        if (!choices.length) return null;
        atom = choices;
        i = j + 1;
      } else if (c === '\\') {
        if (i + 1 >= n) return null;
        const esc = pattern[i + 1];
        atom = esc === 'd' ? digits : esc === 'w' ? word : esc === 's' ? [' '] : [esc];
        if ('DWSbB'.includes(esc)) return null;
        i += 2;
      } else if (c === '.') { atom = 'abcdefghijklmnopqrstuvwxyz'.split(''); i += 1; }
      else if (c === '*' || c === '+' || c === '?' || c === '{') return null;
      else { atom = [c]; i += 1; }
      let loN = 1, hiN = 1;
      if (i < n && '*+?'.includes(pattern[i])) {
        const q = { '*': [0, 3], '+': [1, 3], '?': [0, 1] }[pattern[i]];
        loN = q[0]; hiN = q[1];
        i += 1;
      } else if (i < n && pattern[i] === '{') {
        const j = pattern.indexOf('}', i);
        if (j < 0) return null;
        const parts = pattern.slice(i + 1, j).split(',');
        if (!parts.every((p) => p === '' || /^[0-9]+$/.test(p)) || parts[0] === '' || parts.length > 2) return null;
        loN = parseInt(parts[0], 10);
        hiN = parts.length === 1 ? loN : (parts[1] !== '' ? parseInt(parts[1], 10) : loN + 3);
        if (hiN < loN || hiN > 64) return null;
        i = j + 1;
      }
      atoms.push([atom, loN, hiN]);
    }
    return atoms;
  }
  function stringForPattern(pattern, rng) {
    const atoms = patternAtoms(pattern);
    if (atoms === null) return null;
    let out = '';
    for (const [choices, lo, hi] of atoms) {
      const count = hi > lo ? rng.between(lo, hi) : lo;
      for (let x = 0; x < count; x++) out += rng.pick(choices);
    }
    return out;
  }
  function lowerBound(s) {
    const ex = s.exclusiveMinimum;
    if (isNum(ex)) return [ex, true];
    if (has(s, 'minimum') && isNum(s.minimum)) return [s.minimum, ex === true];
    return null;
  }
  function upperBound(s) {
    const ex = s.exclusiveMaximum;
    if (isNum(ex)) return [ex, true];
    if (has(s, 'maximum') && isNum(s.maximum)) return [s.maximum, ex === true];
    return null;
  }
  function genInteger(s, rng) {
    const low = lowerBound(s), high = upperBound(s);
    let lo = null, hi = null;
    if (low !== null) lo = low[1] ? Math.floor(low[0]) + 1 : Math.ceil(low[0]);
    if (high !== null) hi = high[1] ? Math.ceil(high[0]) - 1 : Math.floor(high[0]);
    if (lo === null) lo = hi === null || hi >= 1 ? 1 : hi - 99;
    if (hi === null) hi = lo + 99;
    hi = Math.min(hi, lo + 99);
    let mult = s.multipleOf;
    if (isNum(mult) && mult === Math.floor(mult) && mult >= 1) {
      const first = Math.ceil(lo / mult) * mult;
      if (first <= hi) return first + mult * rng.between(0, Math.floor((hi - first) / mult));
    }
    return rng.between(lo, hi);
  }
  function genNumber(s, rng) {
    const low = lowerBound(s), high = upperBound(s);
    let lo = null, hi = null;
    if (low !== null) lo = low[1] ? Math.floor(low[0] * 4) + 1 : Math.ceil(low[0] * 4);
    if (high !== null) hi = high[1] ? Math.ceil(high[0] * 4) - 1 : Math.floor(high[0] * 4);
    if (lo === null) lo = hi === null || hi >= 4 ? 4 : hi - 399;
    if (hi === null) hi = lo + 399;
    hi = Math.min(hi, lo + 399);
    const q = rng.between(lo, hi);
    return q % 4 !== 0 ? q / 4 : Math.floor(q / 4);
  }
  function genString(s, rng) {
    let value = null;
    if (typeof s.format === 'string') value = stringForFormat(s.format, rng);
    if (value === null && typeof s.pattern === 'string') value = stringForPattern(s.pattern, rng);
    if (value === null) value = rng.pick(WORDS);
    const lo = s.minLength, hi = s.maxLength;
    if (isNum(lo) && value.length < lo) value += 'x'.repeat(trunc(lo - value.length));
    if (isNum(hi) && value.length > hi) value = value.slice(0, trunc(hi));
    return value;
  }
  function genValue(doc, schema, rng, depth, stack) {
    depth = depth || 0;
    stack = stack || [];
    if (depth > 12) throw new SpecError('a schema requires itself, so no valid value can be generated');
    if (isObj(schema) && typeof schema.$ref === 'string') {
      if (stack.includes(schema.$ref)) return CYCLE;
      stack = stack.concat([schema.$ref]);
    }
    const s = flatten(doc, schema);
    if (has(s, 'example')) return clone(s.example);
    if (Array.isArray(s.examples) && s.examples.length) return clone(s.examples[0]);
    if (has(s, 'default')) return clone(s.default);
    if (has(s, 'const')) return clone(s.const);
    if (Array.isArray(s.enum) && s.enum.length) return clone(s.enum[0]);
    const t = schemaType(s);
    if (t === 'object' || (t === null && has(s, 'properties'))) {
      const out = {};
      const required = Array.isArray(s.required) ? s.required : [];
      const props = isObj(s.properties) ? s.properties : {};
      for (const key of Object.keys(props)) {
        const sub = props[key];
        if (flatten(doc, sub).readOnly === true) continue;
        if (depth >= MAX_DEPTH && !required.includes(key)) continue;
        let value = genValue(doc, sub, rng, depth + 1, stack);
        if (value === CYCLE) {
          if (!required.includes(key)) continue;
          value = genValue(doc, sub, rng, depth + 1);
        }
        out[key] = value;
      }
      return out;
    }
    if (t === 'array') {
      const lo = isNum(s.minItems) ? s.minItems : 0;
      const hi = isNum(s.maxItems) ? s.maxItems : 100;
      let n = Math.max(trunc(lo), 1);
      n = Math.min(n, trunc(hi));
      if (depth >= MAX_DEPTH && lo === 0) n = 0;
      const out = [];
      for (let x = 0; x < n; x++) {
        const item = genValue(doc, s.items, rng, depth + 1, stack);
        if (item === CYCLE) return [];
        out.push(item);
      }
      return out;
    }
    if (t === 'integer') return genInteger(s, rng);
    if (t === 'number') return genNumber(s, rng);
    if (t === 'boolean') return true;
    if (t === 'null') return null;
    return genString(s, rng);
  }
  function wrongTypeValue(s) {
    const t = schemaType(s);
    if (t === 'string') return 12345;
    if (t === 'integer' || t === 'number') return 'not-a-number';
    if (t === 'boolean') return 'not-a-boolean';
    if (t === 'array') return 'not-a-list';
    if (t === 'object') return 'not-an-object';
    return null;
  }
  function violations(doc, schema, rng) {
    const s = flatten(doc, schema);
    const out = [];
    const t = schemaType(s);
    if (Array.isArray(s.enum) && s.enum.length && s.enum.every((x) => typeof x === 'string')) out.push(['not_in_enum', 'invalid-value']);
    if (t === 'integer' || t === 'number') {
      const low = lowerBound(s), high = upperBound(s);
      if (low !== null) out.push(['below_minimum', low[1] ? low[0] : low[0] - 1]);
      if (high !== null) out.push(['above_maximum', high[1] ? high[0] : high[0] + 1]);
    }
    if (t === 'string') {
      const lo = s.minLength, hi = s.maxLength;
      if (isNum(lo) && lo >= 1) out.push(['too_short', 'x'.repeat(trunc(lo - 1))]);
      if (isNum(hi) && hi <= 1000) out.push(['too_long', 'x'.repeat(trunc(hi + 1))]);
    }
    if (t === 'array') {
      const lo = s.minItems, hi = s.maxItems;
      if (isNum(lo) && lo >= 1) out.push(['too_few_items', []]);
      if (isNum(hi) && hi <= 100) {
        const item = genValue(doc, s.items, rng, 1);
        const items = [];
        for (let x = 0; x < trunc(hi) + 1; x++) items.push(clone(item));
        out.push(['too_many_items', items]);
      }
    }
    return out;
  }

  // ---------- cases ----------
  const SKIP_HEADERS = ['authorization', 'accept', 'content-type'];
  function encodeSegment(value) {
    let text;
    if (typeof value === 'boolean') text = value ? 'true' : 'false';
    else if (isNum(value) && value === Math.floor(value)) text = String(trunc(value));
    else text = String(value);
    let out = '';
    for (const byte of new TextEncoder().encode(text)) {
      const ch = String.fromCharCode(byte);
      if ((/[A-Za-z0-9]/.test(ch) && byte < 128) || '-._~'.includes(ch)) out += ch;
      else out += '%' + byte.toString(16).toUpperCase().padStart(2, '0');
    }
    return out;
  }
  function formatPath(template, values) {
    let out = template;
    for (const name of Object.keys(values)) out = out.split('{' + name + '}').join(encodeSegment(values[name]));
    return out;
  }
  function paramValue(doc, p, rng) {
    if (p.has_example) return clone(p.example);
    return genValue(doc, p.schema, rng);
  }
  function pathNames(template) {
    const names = [];
    let i = 0;
    for (;;) {
      const a = template.indexOf('{', i);
      if (a < 0) return names;
      const b = template.indexOf('}', a);
      if (b < 0) return names;
      names.push(template.slice(a + 1, b));
      i = b + 1;
    }
  }
  function validRequest(doc, op, rng) {
    const pathParams = {};
    for (const p of op.parameters) if (p.in === 'path') pathParams[p.name] = p;
    const pathValues = {};
    for (const name of pathNames(op.path)) {
      const p = has(pathParams, name) ? pathParams[name] : { name, has_example: false, schema: {} };
      pathValues[name] = paramValue(doc, p, rng);
    }
    const query = {}, headers = {};
    for (const p of op.parameters) {
      if (p.in === 'query' && (p.required || p.has_example)) query[p.name] = paramValue(doc, p, rng);
      else if (p.in === 'header' && p.required && !SKIP_HEADERS.includes(p.name.toLowerCase())) headers[p.name] = paramValue(doc, p, rng);
    }
    const body = op.body;
    let hasBody = false, bodyValue = null;
    if (body !== null && body.supported) {
      hasBody = true;
      bodyValue = body.has_example ? clone(body.example) : genValue(doc, body.schema, rng);
    }
    return { path_values: pathValues, query, headers, has_body: hasBody, body: bodyValue };
  }
  function successStatuses(op) {
    const out = [];
    for (const code of Object.keys(op.responses)) {
      const resp = op.responses[code];
      let key;
      if (code.length === 3 && code[0] === '2' && /^[0-9]+$/.test(code.slice(1))) key = parseInt(code, 10);
      else if (code === '2XX') key = code;
      else continue;
      out.push([key, resp.json && resp.schema !== null ? resp.schema : null]);
    }
    return out;
  }
  function makeCase(kind, suffix, docLine, req, extra) {
    return Object.assign({ kind, suffix, doc: docLine, request: req }, extra || {});
  }
  function withReq(req, changes) { return Object.assign(clone(req), changes); }
  function planOperation(doc, op, seed, authChecks) {
    const label = opLabel(op);
    const rng = new Rng(seed + '|' + op.method + '|' + op.path);
    const base = validRequest(doc, op, rng);
    const cases = [];
    cases.push(makeCase('happy', 'happy_path', label + ' succeeds and the response matches the spec.', base, { statuses: successStatuses(op) }));
    if (authChecks && op.requires_auth) {
      cases.push(makeCase('auth', 'requires_auth', label + ' without credentials is rejected with 401 or 403.', base, { no_auth: true }));
    }
    const declared = {};
    for (const p of op.parameters) if (p.in === 'path') declared[p.name] = p;
    let count = 0;
    for (const name of Object.keys(base.path_values)) {
      if (count >= 4) break;
      const p = has(declared, name) ? declared[name] : { schema: {} };
      const s = flatten(doc, p.schema);
      const slugged = slug(name);
      const t = schemaType(s);
      let unknown;
      if (t === 'integer' || t === 'number') unknown = 987654321;
      else if (s.format === 'uuid') unknown = '00000000-0000-0000-0000-000000000000';
      else unknown = 'nonexistent-0000';
      cases.push(makeCase('negative', 'path_' + slugged + '_unknown',
        label + ' with a ' + name + ' that does not exist is rejected with a 4xx status.',
        withReq(base, { path_values: Object.assign({}, base.path_values, { [name]: unknown }) })));
      count += 1;
      const bad = wrongTypeValue(s);
      if (bad !== null && t !== 'string') {
        cases.push(makeCase('negative', 'path_' + slugged + '_wrong_type',
          label + ' with a non-' + t + ' ' + name + ' is rejected with a 4xx status.',
          withReq(base, { path_values: Object.assign({}, base.path_values, { [name]: bad }) })));
        count += 1;
      }
      for (const [label2, badValue] of violations(doc, p.schema, rng)) {
        if (count >= 4) break;
        if (label2 === 'not_in_enum') continue;
        cases.push(makeCase('negative', 'path_' + slugged + '_' + label2,
          label + ' with ' + name + ' ' + label2.split('_').join(' ') + ' is rejected with a 4xx status.',
          withReq(base, { path_values: Object.assign({}, base.path_values, { [name]: badValue }) })));
        count += 1;
      }
    }
    count = 0;
    for (const p of op.parameters) {
      if (p.in !== 'query' || count >= 4) continue;
      const s = flatten(doc, p.schema);
      const slugged = slug(p.name);
      if (p.required && has(base.query, p.name)) {
        const q = {};
        for (const k of Object.keys(base.query)) if (k !== p.name) q[k] = base.query[k];
        cases.push(makeCase('negative', 'query_' + slugged + '_missing',
          label + ' without the required query parameter "' + p.name + '" is rejected with a 4xx status.', withReq(base, { query: q })));
        count += 1;
      }
      const found = [];
      const bad = wrongTypeValue(s);
      if (bad !== null && schemaType(s) !== 'string') found.push(['wrong_type', bad]);
      for (const v of violations(doc, p.schema, rng)) found.push(v);
      for (const [label2, badValue] of found) {
        if (count >= 4) break;
        const q = Object.assign({}, base.query);
        q[p.name] = badValue;
        cases.push(makeCase('negative', 'query_' + slugged + '_' + label2,
          label + ' with query parameter "' + p.name + '" ' + label2.split('_').join(' ') + ' is rejected with a 4xx status.', withReq(base, { query: q })));
        count += 1;
      }
    }
    const bodyOp = op.body;
    if (base.has_body && isObj(base.body) && bodyOp !== null) {
      const s = flatten(doc, bodyOp.schema);
      const props = isObj(s.properties) ? s.properties : {};
      const required = Array.isArray(s.required) ? s.required : [];
      const value = base.body;
      const readonly = (key) => flatten(doc, props[key]).readOnly === true;
      let n = 0;
      for (const key of required) {
        if (n >= 3) break;
        if (has(value, key) && !readonly(key)) {
          const trimmed = {};
          for (const k of Object.keys(value)) if (k !== key) trimmed[k] = value[k];
          cases.push(makeCase('negative', 'body_' + slug(key) + '_missing',
            label + ' without the required body field "' + key + '" is rejected with a 4xx status.', withReq(base, { body: trimmed })));
          n += 1;
        }
      }
      n = 0;
      for (const key of Object.keys(props)) {
        if (n >= 2) break;
        if (!has(value, key) || readonly(key)) continue;
        const bad = wrongTypeValue(flatten(doc, props[key]));
        if (bad === null) continue;
        const changed = Object.assign({}, value);
        changed[key] = bad;
        cases.push(makeCase('negative', 'body_' + slug(key) + '_wrong_type',
          label + ' with a wrong type for body field "' + key + '" is rejected with a 4xx status.', withReq(base, { body: changed })));
        n += 1;
      }
      n = 0;
      for (const key of Object.keys(props)) {
        if (n >= 6) break;
        if (!has(value, key) || readonly(key)) continue;
        for (const [label2, badValue] of violations(doc, props[key], rng)) {
          if (n >= 6) break;
          const changed = Object.assign({}, value);
          changed[key] = badValue;
          cases.push(makeCase('negative', 'body_' + slug(key) + '_' + label2,
            label + ' with body field "' + key + '" ' + label2.split('_').join(' ') + ' is rejected with a 4xx status.', withReq(base, { body: changed })));
          n += 1;
        }
      }
    }
    return cases;
  }
  function uniqueNames(opsCases) {
    const used = new Set();
    for (const [op, cases] of opsCases) {
      const base = opName(op);
      for (const c of cases) {
        const name = 'test_' + base + '_' + c.suffix;
        let candidate = name, i = 2;
        while (used.has(candidate)) { candidate = name + '_' + i; i += 1; }
        used.add(candidate);
        c.name = candidate;
      }
    }
  }

  // ---------- python source formatting ----------
  const WIDTH = 84;
  const jstr = (s) => JSON.stringify(String(s));
  function scalar(v) {
    if (v === null) return 'None';
    if (v === true) return 'True';
    if (v === false) return 'False';
    if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(v);
    return jstr(v);
  }
  function flat(v) {
    if (Array.isArray(v)) return '[' + v.map(flat).join(', ') + ']';
    if (isObj(v)) return '{' + Object.keys(v).map((k) => jstr(k) + ': ' + flat(v[k])).join(', ') + '}';
    return scalar(v);
  }
  function literal(v, indent) {
    indent = indent || 0;
    const one = flat(v);
    const isContainer = Array.isArray(v) || isObj(v);
    const empty = Array.isArray(v) ? v.length === 0 : isObj(v) && Object.keys(v).length === 0;
    if (!isContainer || empty || indent + one.length <= WIDTH) return one;
    const pad = ' '.repeat(indent + 4);
    if (isObj(v)) {
      const lines = Object.keys(v).map((k) => pad + jstr(k) + ': ' + literal(v[k], indent + 4) + ',');
      return '{\n' + lines.join('\n') + '\n' + ' '.repeat(indent) + '}';
    }
    const lines = v.map((x) => pad + literal(x, indent + 4) + ',');
    return '[\n' + lines.join('\n') + '\n' + ' '.repeat(indent) + ']';
  }

  // ---------- rendering ----------
  const SCHEMA_MAP = ['properties', 'patternProperties', '$defs', 'definitions', 'dependentSchemas'];
  const SCHEMA_ONE = ['items', 'additionalProperties', 'not', 'contains', 'propertyNames', 'if', 'then', 'else', 'unevaluatedItems', 'unevaluatedProperties', 'additionalItems'];
  const SCHEMA_LIST = ['allOf', 'anyOf', 'oneOf', 'prefixItems'];
  const DROP = ['example', 'examples', 'xml', 'externalDocs', 'discriminator', 'readOnly', 'writeOnly', 'deprecated', 'description', 'title'];
  const LINE = 88;
  const safeText = (t) => String(t).split('\\').join('/').split('"').join("'").split('\n').join(' ').split('\r').join(' ');

  function toJsonSchema(node, v30) {
    if (!isObj(node)) return node;
    let out = {};
    for (const k of Object.keys(node)) {
      const v = node[k];
      if (DROP.includes(k) || (v30 && k === 'nullable')) continue;
      if (k === '$ref') {
        if (typeof v !== 'string' || !v.startsWith('#/components/schemas/')) {
          throw new SpecError('schema $ref ' + JSON.stringify(v) + ' is not supported; use #/components/schemas/...');
        }
        out[k] = v;
      } else if (SCHEMA_MAP.includes(k) && isObj(v)) {
        const m = {};
        for (const pk of Object.keys(v)) m[pk] = toJsonSchema(v[pk], v30);
        out[k] = m;
      } else if (SCHEMA_ONE.includes(k)) out[k] = toJsonSchema(v, v30);
      else if (SCHEMA_LIST.includes(k) && Array.isArray(v)) out[k] = v.map((x) => toJsonSchema(x, v30));
      else if (v30 && k === 'minimum' && node.exclusiveMinimum === true) out.exclusiveMinimum = v;
      else if (v30 && k === 'maximum' && node.exclusiveMaximum === true) out.exclusiveMaximum = v;
      else if (v30 && (k === 'exclusiveMinimum' || k === 'exclusiveMaximum') && typeof v === 'boolean') continue;
      else out[k] = v;
    }
    if (v30 && node.nullable === true) {
      const t = out.type;
      if (typeof t === 'string') out.type = [t, 'null'];
      else if (Array.isArray(t) && !t.includes('null')) out.type = t.concat(['null']);
      if (Array.isArray(out.enum) && !out.enum.includes(null)) out.enum = out.enum.concat([null]);
      if (t === undefined) out = { anyOf: [out, { type: 'null' }] };
    }
    return out;
  }
  function authSchemes(doc) {
    const comps = isObj(doc.components) ? doc.components : null;
    const raw = comps && isObj(comps.securitySchemes) ? comps.securitySchemes : null;
    const found = [];
    if (raw) {
      for (const name of Object.keys(raw)) {
        const s = deref(doc, raw[name]);
        if (!isObj(s)) continue;
        let kind = null;
        if (s.type === 'http' && String(s.scheme === undefined ? '' : s.scheme).toLowerCase() === 'basic') kind = 'basic';
        else if (['http', 'oauth2', 'openIdConnect'].includes(s.type)) kind = 'bearer';
        else if (s.type === 'apiKey' && ['header', 'query', 'cookie'].includes(s.in)) kind = 'apikey';
        if (kind) found.push([kind, { name: String(name), scheme: s }]);
      }
    }
    const out = [];
    for (const [kind, info] of found) {
      const many = found.filter(([k]) => k === kind).length > 1;
      const suffix = many ? '_' + slug(info.name).toUpperCase() : '';
      if (kind === 'bearer') out.push({ kind: 'bearer', env: 'API_BEARER_TOKEN' + suffix });
      else if (kind === 'basic') out.push({ kind: 'basic', env_user: 'API_BASIC_USER' + suffix, env_password: 'API_BASIC_PASSWORD' + suffix });
      else out.push({ kind: 'apikey', in: info.scheme.in, name: String(info.scheme.name === undefined ? 'api_key' : info.scheme.name), env: 'API_KEY' + suffix });
    }
    return out;
  }
  function callText(indent, head, args) {
    const one = indent + head + '(' + args.join(', ') + ')';
    if (one.length <= LINE || !args.length) return one;
    return indent + head + '(\n' + args.map((a) => indent + '    ' + a + ',').join('\n') + '\n' + indent + ')';
  }
  const flatKey = (k) => (typeof k === 'string' ? jstr(k) : String(k));
  function statusesCall(statuses, v30) {
    if (!statuses.length) return '    check_response(response)';
    const entries = statuses.map(([k, s]) => [k, s === null ? null : toJsonSchema(s, v30)]);
    const text = '{' + entries.map(([k, s]) => flatKey(k) + ': ' + flat(s)).join(', ') + '}';
    const one = '    check_response(response, ' + text + ')';
    if (one.length <= LINE) return one;
    const lines = entries.map(([k, s]) => '            ' + flatKey(k) + ': ' + literal(s, 12) + ',').join('\n');
    return '    check_response(\n        response,\n        {\n' + lines + '\n        },\n    )';
  }
  function renderCase(op, c, destructive, v30, used) {
    const req = c.request;
    const lines = [];
    if (destructive.has(op.method)) lines.push('@pytest.mark.destructive');
    lines.push('@pytest.mark.' + c.kind);
    lines.push('def ' + c.name + '(api):');
    lines.push('    """' + safeText(c.doc) + '"""');
    const args = [jstr(formatPath(op.path, req.path_values))];
    if (Object.keys(req.query).length) args.push('params=' + literal(req.query, 4));
    if (Object.keys(req.headers).length) args.push('headers=' + literal(req.headers, 4));
    if (req.has_body) {
      const keyword = op.body.kind === 'json' ? 'json' : 'data';
      lines.push('    body = ' + literal(req.body, 4));
      args.push(keyword + '=body');
    }
    if (c.no_auth) args.push('auth=False');
    lines.push(callText('    ', 'response = api.' + op.method.toLowerCase(), args));
    if (c.kind === 'happy') { lines.push(statusesCall(c.statuses, v30)); used.add('check_response'); }
    else if (c.kind === 'auth') { lines.push('    assert_auth_rejected(response)'); used.add('assert_auth_rejected'); }
    else { lines.push('    assert_client_error(response)'); used.add('assert_client_error'); }
    return lines.join('\n');
  }
  function generate(doc, opts) {
    opts = opts || {};
    const seed = opts.seed === undefined ? 0 : opts.seed;
    const client = opts.client || 'requests';
    const baseUrl = opts.baseUrl === undefined ? null : opts.baseUrl;
    const authChecks = opts.authChecks === undefined ? true : opts.authChecks;
    const destructive = opts.destructive || ['DELETE', 'PUT', 'PATCH'];
    if (client !== 'requests' && client !== 'httpx') throw new SpecError('unknown client ' + JSON.stringify(client) + '; use requests or httpx');
    const v30 = String(doc.openapi === undefined ? '' : doc.openapi).startsWith('3.0');
    const info = isObj(doc.info) ? doc.info : {};
    const title = safeText(info.title || 'the API');
    const version = safeText(info.version || '');
    const apiName = (title + ' ' + version).trim();
    const dset = new Set(destructive.map((m) => m.toUpperCase()));

    const plans = [];
    const skipped = [];
    for (const op of collectOperations(doc)) {
      const body = op.body;
      if (body !== null && !body.supported) {
        skipped.push({ operation: opLabel(op), reason: 'request body type ' + body.content_type + ' is not supported' });
        continue;
      }
      plans.push([op, planOperation(doc, op, seed, authChecks)]);
    }
    uniqueNames(plans);
    const byTag = new Map();
    const tagNames = new Map();
    for (const [op, cases] of plans) {
      const tag = op.tag || 'default';
      const key = slug(tag);
      if (!byTag.has(key)) byTag.set(key, []);
      byTag.get(key).push([op, cases]);
      if (!tagNames.has(key)) tagNames.set(key, tag);
    }
    const files = {};
    const counts = { tests: 0, happy: 0, negative: 0, auth: 0, destructive: 0 };
    const stamp = 'Generated by specprobe ' + DATA.version + ' (seed ' + seed + '). Re-generate instead of editing.';
    for (const key of Array.from(byTag.keys()).sort()) {
      const used = new Set();
      const blocks = [];
      for (const [op, cases] of byTag.get(key)) {
        for (const c of cases) {
          blocks.push(renderCase(op, c, dset, v30, used));
          counts.tests += 1;
          counts[c.kind] += 1;
          if (dset.has(op.method)) counts.destructive += 1;
        }
      }
      const head = '"""Tests for the "' + safeText(tagNames.get(key)) + '" tag of ' + apiName + '.\n\n' + stamp + '\n"""\n\n' +
        'import pytest\n\nfrom apicheck import ' + Array.from(used).sort().join(', ') + '\n';
      files['test_' + key + '.py'] = head + '\n\n' + blocks.join('\n\n\n') + '\n';
    }
    const comps = isObj(doc.components) ? doc.components : {};
    const rawSchemas = isObj(comps.schemas) ? comps.schemas : {};
    const schemas = {};
    for (const name of Object.keys(rawSchemas)) schemas[name] = toJsonSchema(rawSchemas[name], v30);
    files['spec_schemas.py'] = '"""JSON Schemas of the components of ' + apiName + ', converted for jsonschema.\n\n' + stamp + '\n"""\n\n' +
      'COMPONENTS = ' + literal({ schemas }, 0) + '\n';
    files['apicheck.py'] = DATA.apicheck[client];

    const servers = Array.isArray(doc.servers) ? doc.servers : [];
    let defaultUrl = baseUrl;
    if (defaultUrl === null && servers.length && isObj(servers[0])) {
      const url = String(servers[0].url === undefined ? '' : servers[0].url);
      let host = '';
      if (url.includes('://')) host = url.split('://').slice(1).join('://').split('/')[0];
      host = host.split('@').pop();
      if (['localhost', '127.0.0.1', '[::1]', '0.0.0.0'].includes(host.split(':')[0]) && !url.includes('{')) defaultUrl = url;
    }
    const schemes = authSchemes(doc);
    let envDoc = '';
    for (const s of schemes) {
      if (s.kind === 'bearer') envDoc += '  ' + s.env + '  bearer token placeholder for protected operations\n';
      else if (s.kind === 'basic') envDoc += '  ' + s.env_user + ' / ' + s.env_password + '  basic credentials placeholders\n';
      else envDoc += '  ' + s.env + '  API key sent in the ' + s.in + ' as ' + s.name + '\n';
    }
    const methods = Array.from(dset).sort();
    const rep = (text, a, b) => text.split(a).join(b);
    let conftest = DATA.conftest;
    conftest = rep(conftest, '__ENV_DOC__', envDoc);
    conftest = rep(conftest, '__DESTRUCTIVE_DOC__', methods.length ? methods.join('/') : 'destructive');
    conftest = rep(conftest, '__BASE_URL__', defaultUrl ? jstr(defaultUrl) : 'None');
    conftest = rep(conftest, '__METHODS__', flat(methods));
    conftest = rep(conftest, '__SCHEMES__', literal(schemes, 0));
    files['conftest.py'] = conftest;
    return { files, counts, skipped };
  }

  // ---------- lint ----------
  const RULES = DATA.rules;
  function finding(code, where, detail) {
    const [severity, message] = RULES[code];
    return { severity, code, where, message: message + (detail ? ' (' + detail + ')' : '') };
  }
  function lintDocument(doc) {
    const findings = [];
    const ops = collectOperations(doc);
    if (!(Array.isArray(doc.servers) && doc.servers.length)) findings.push(finding('no-servers', '(document)'));
    const comps = isObj(doc.components) ? doc.components : {};
    const hasSchemes = isObj(comps.securitySchemes) && Object.keys(comps.securitySchemes).length > 0;
    const cov = {
      operations: ops.length, with_operation_id: 0, with_tag: 0, with_request_example: 0, with_request_body: 0,
      with_success_body: 0, with_success_schema: 0, with_error_response: 0, requiring_auth: 0,
    };
    for (const op of ops) {
      const where = opLabel(op);
      if (op.operation_id) cov.with_operation_id += 1; else findings.push(finding('no-operation-id', where));
      if (op.tag) cov.with_tag += 1; else findings.push(finding('no-tags', where));
      const body = op.body;
      if (body !== null) {
        if (!body.supported) findings.push(finding('unsupported-body', where, body.content_type));
        else {
          cov.with_request_body += 1;
          if (body.has_example) cov.with_request_example += 1;
          else if (body.kind === 'json') findings.push(finding('no-request-example', where));
          const s = flatten(doc, body.schema);
          if (schemaType(s) === 'object' && isObj(s.properties) && Object.keys(s.properties).length && !(Array.isArray(s.required) && s.required.length)) {
            findings.push(finding('no-required-fields', where));
          }
        }
      }
      for (const p of op.parameters) {
        if (p.required && (p.in === 'path' || p.in === 'query') && !p.has_example) {
          const s = flatten(doc, p.schema);
          if (!(p.has_default || has(s, 'enum') || has(s, 'const'))) findings.push(finding('no-param-example', where, p.in + ' parameter ' + p.name));
        }
      }
      const codes = Object.keys(op.responses);
      const success = codes.filter((c) => c.startsWith('2')).map((c) => op.responses[c]);
      if (!success.length) findings.push(finding('no-success-response', where));
      else {
        if (success.some((r) => r.has_content)) {
          cov.with_success_body += 1;
          if (success.some((r) => r.json && r.schema !== null)) cov.with_success_schema += 1;
        }
        for (const code of codes) {
          if (!code.startsWith('2')) continue;
          const r = op.responses[code];
          if (r.has_content && !(r.json && r.schema !== null)) findings.push(finding('no-response-schema', where, code));
          else if ((code === '200' || code === '201') && !r.has_content) findings.push(finding('no-response-body', where, code));
          else if (r.json && !r.has_example) findings.push(finding('no-response-example', where, code));
        }
      }
      const errors = codes.filter((c) => c.startsWith('4'));
      if (errors.length || codes.includes('default')) cov.with_error_response += 1;
      if (!errors.length && !codes.includes('default')) findings.push(finding('no-error-responses', where));
      for (const code of errors) {
        const r = op.responses[code];
        if (!(r.json && r.schema !== null)) findings.push(finding('no-error-schema', where, code));
      }
      if (op.requires_auth) {
        cov.requiring_auth += 1;
        if (!['401', '403', 'default'].some((c) => codes.includes(c))) findings.push(finding('auth-without-401', where));
      } else if (hasSchemes && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(op.method) && !op.security.length) {
        findings.push(finding('unprotected-write', where));
      }
    }
    return { findings, coverage: cov };
  }
  function countBySeverity(findings) {
    const out = { error: 0, warn: 0, info: 0 };
    for (const f of findings) out[f.severity] += 1;
    return out;
  }
  function coverageRows(cov) {
    const ops = cov.operations;
    return [
      ['operations with an operationId', cov.with_operation_id, ops],
      ['operations with a tag', cov.with_tag, ops],
      ['request bodies with an example', cov.with_request_example, cov.with_request_body],
      ['operations with a body in a 2xx response that has a schema', cov.with_success_schema, cov.with_success_body],
      ['operations with a documented 4xx or default response', cov.with_error_response, ops],
    ];
  }
  const pct = (n, of) => (of ? Math.floor((200 * n + of) / (2 * of)) + '%' : 'n/a');
  function titleOf(doc) {
    const info = isObj(doc.info) ? doc.info : {};
    return ((info.title === undefined ? 'API' : info.title) + ' ' + (info.version === undefined ? '' : info.version)).trim();
  }
  function renderLintText(doc, result, coverageOnly) {
    const cov = result.coverage;
    const counts = countBySeverity(result.findings);
    const lines = [titleOf(doc) + ' (OpenAPI ' + doc.openapi + '): ' + cov.operations + ' operations', ''];
    if (coverageOnly) { /* summary only */ }
    else if (result.findings.length) {
      const width = Math.max(...result.findings.map((f) => f.code.length));
      for (const f of result.findings) lines.push(f.severity.toUpperCase().padEnd(5) + ' ' + f.code.padEnd(width) + '  ' + f.where + ': ' + f.message);
    } else lines.push('No findings.');
    if (coverageOnly) lines.push('Testability coverage'); else lines.push('', 'Testability coverage');
    for (const [label, n, of] of coverageRows(cov)) lines.push('  ' + label + ': ' + n + '/' + of + ' (' + pct(n, of) + ')');
    if (!coverageOnly) lines.push('', counts.error + ' errors, ' + counts.warn + ' warnings, ' + counts.info + ' notes');
    return lines.join('\n') + '\n';
  }
  function renderLintMarkdown(doc, result) {
    const cov = result.coverage;
    const counts = countBySeverity(result.findings);
    const lines = [
      '## Spec gaps for ' + titleOf(doc), '',
      cov.operations + ' operations: ' + counts.error + ' errors, ' + counts.warn + ' warnings, ' + counts.info + ' notes.', '',
      '| Severity | Rule | Where | Detail |', '| --- | --- | --- | --- |',
    ];
    for (const f of result.findings) lines.push('| ' + f.severity + ' | ' + f.code + ' | `' + f.where + '` | ' + f.message + ' |');
    lines.push('', '| Coverage | Count | Share |', '| --- | --- | --- |');
    for (const [label, n, of] of coverageRows(cov)) lines.push('| ' + label + ' | ' + n + '/' + of + ' | ' + pct(n, of) + ' |');
    return lines.join('\n') + '\n';
  }

  return {
    SpecError, version: DATA.version, parseText, loadSpecText, generate, lintDocument, renderLintText, renderLintMarkdown,
    countBySeverity, Rng, fnv1a, sampleText: DATA.sample,
  };
});
