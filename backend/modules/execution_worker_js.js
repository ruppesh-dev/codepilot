#!/usr/bin/env node
/**
 * Untrusted-side JS test runner (inside sandbox). Same contract as execution_worker.py:
 *   node execution_worker_js.js <workdir> <entrypoint> <per_test_timeout_seconds>
 * Reads solution.js + calls.json, writes results.json. Expected answers never enter here.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const workdir = path.resolve(process.argv[2]);
const entrypoint = process.argv[3];
const perTestTimeout = Math.max(1, parseInt(process.argv[4] || '5', 10));

const solutionPath = path.join(workdir, 'solution.js');
const callsPath = path.join(workdir, 'calls.json');
const resultPath = path.join(workdir, 'results.json');

let SOURCE = '';
let CALLS = [];
try {
  SOURCE = fs.readFileSync(solutionPath, 'utf8');
  CALLS = JSON.parse(fs.readFileSync(callsPath, 'utf8'));
} catch (err) {
  fs.writeFileSync(resultPath, JSON.stringify({ results: [], load_error: String(err.message || err) }));
  process.exit(0);
}
try {
  fs.unlinkSync(solutionPath);
  fs.unlinkSync(callsPath);
} catch (_) { /* ignore */ }

function normalise(value) {
  if (Array.isArray(value)) return value.map(normalise);
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[String(k)] = normalise(v);
    return out;
  }
  return value;
}

function jsonable(value) {
  try {
    JSON.stringify(value);
    return value;
  } catch (_) {
    return String(value).slice(0, 500);
  }
}

let loadError = null;
let fn = null;
try {
  const module = { exports: {} };
  const sandbox = {
    module,
    exports: module.exports,
    console: { log() {}, warn() {}, error() {}, info() {} },
    require(name) {
      if (name === 'module' || name === 'exports') return module.exports;
      throw new Error(`require('${name}') is not allowed`);
    },
  };
  vm.runInNewContext(SOURCE, sandbox, { filename: 'solution.js', timeout: perTestTimeout * 1000 });
  const exported = sandbox.module.exports || {};
  fn = exported[entrypoint] || sandbox[entrypoint];
  if (typeof fn !== 'function') {
    loadError = `Entrypoint '${entrypoint}' was not found as a function (export it via module.exports).`;
  }
} catch (err) {
  loadError = String(err && err.message ? err.message : err);
}

const results = [];
if (!loadError) {
  for (const call of CALLS) {
    const id = call.id;
    const args = Array.isArray(call.args) ? call.args : [];
    try {
      let timedOut = false;
      const timer = setTimeout(() => { timedOut = true; }, perTestTimeout * 1000);
      const value = fn(...args.map((a) => JSON.parse(JSON.stringify(a))));
      clearTimeout(timer);
      if (timedOut) {
        results.push({ id, ok: false, error: 'time limit exceeded' });
      } else {
        results.push({ id, ok: true, value: jsonable(normalise(value)) });
      }
    } catch (err) {
      results.push({ id, ok: false, error: String(err && err.message ? err.message : err).slice(0, 500) });
    }
  }
}

fs.writeFileSync(resultPath, JSON.stringify({ results, load_error: loadError }));
