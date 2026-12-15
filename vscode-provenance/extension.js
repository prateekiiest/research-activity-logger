'use strict';
const vscode = require('vscode');
const crypto = require('crypto');
const { execFile } = require('child_process');
const fs = require('fs');
const path = require('path');
const {
  AI_EXTENSIONS, COMPANIONS, classifyChange, texAuthorshipSummary, overleafPath,
  shingles, overlapShare, aiSourceOf, attributeInsert,
} = require('./classify');

const DIR = '.writing-provenance';
const LOG = 'vscode-events.jsonl';
const ZERO = '0'.repeat(64);
const OVERLEAF_SCHEME = 'overleaf-workshop';

let enabled = false;
let extensionContext;
const lastHashes = new Map();
const lastTexSummaries = new Map();
let lastEnvironment = null;
let statusItem;
/** Last known text per open tracked document, kept in memory only, to tell internal cut/paste moves from external pastes. */
const prevTexts = new Map();
const CONSENT = 'consent.json';
const REPORT_DIR = path.join(DIR, 'reports');

const cfg = () => vscode.workspace.getConfiguration('writingProvenance');
const hash = (v) => crypto.createHash('sha256').update(v).digest('hex');
const canonical = (v) => JSON.stringify(v);

// ---------------------------------------------------------------------------
// Where evidence is written
// ---------------------------------------------------------------------------

function hasLocalWorkspace() {
  return (vscode.workspace.workspaceFolders || []).some((f) => f.uri.scheme === 'file');
}

function hasOverleafWorkspace() {
  return (vscode.workspace.workspaceFolders || []).some((f) => f.uri.scheme === OVERLEAF_SCHEME);
}

/** First local (file:) workspace folder, else the configured evidence root, else extension storage for Overleaf remote mode. */
function root() {
  const local = (vscode.workspace.workspaceFolders || []).find((f) => f.uri.scheme === 'file');
  if (local) return local.uri.fsPath;
  const configured = cfg().get('evidenceRoot', '');
  if (configured) return configured;
  if (extensionContext && hasOverleafWorkspace()) {
    return path.join(extensionContext.globalStorageUri.fsPath, 'overleaf-workshop-evidence');
  }
  return undefined;
}

function paths() {
  const r = root();
  if (!r) throw new Error('Open a workspace folder first.');
  const dir = path.join(r, DIR);
  return { dir, log: path.join(dir, LOG), snapshots: path.join(dir, 'vscode-snapshots') };
}

// ---------------------------------------------------------------------------
// Which documents are tracked
// ---------------------------------------------------------------------------

function isOverleaf(doc) { return doc.uri.scheme === OVERLEAF_SCHEME; }

function rel(doc) {
  if (isOverleaf(doc)) return overleafPath(doc.uri.path);
  const r = root();
  if (r && doc.uri.scheme === 'file') {
    const p = path.relative(r, doc.uri.fsPath);
    if (!p.startsWith('..') && !path.isAbsolute(p)) return p;
  }
  return path.basename(doc.uri.fsPath);
}

function tracksExtension(filePath) {
  return cfg().get('trackExtensions', []).includes(path.extname(filePath).toLowerCase());
}

function eligible(doc) {
  if (!doc || doc.isClosed || !root()) return false;
  if (isOverleaf(doc)) return cfg().get('trackOverleafWorkshop', true) && tracksExtension(doc.uri.path);
  if (doc.uri.scheme !== 'file') return false;
  const p = path.relative(root(), doc.uri.fsPath);
  if (p.startsWith('..') || path.isAbsolute(p)) return false;
  const parts = p.split(path.sep);
  if (parts.includes(DIR) || parts.includes('.git')) return false;
  return tracksExtension(doc.uri.fsPath);
}

function sourceFields(doc) {
  return isOverleaf(doc) ? { document_source: 'overleaf-workshop-remote' } : {};
}

// ---------------------------------------------------------------------------
// Hash-chained append-only log (format unchanged from v0.1)
// ---------------------------------------------------------------------------

function lastEventHash(log) {
  if (!fs.existsSync(log)) return ZERO;
  const lines = fs.readFileSync(log, 'utf8').split('\n').filter(Boolean);
  if (!lines.length) return ZERO;
  try { return JSON.parse(lines[lines.length - 1]).event_hash || ZERO; } catch (_) { return 'INVALID_LOG'; }
}

function append(fields) {
  const p = paths();
  fs.mkdirSync(p.dir, { recursive: true, mode: 0o700 });
  const e = {
    schema: 'writing-provenance/v1',
    observed_at_utc: new Date().toISOString(),
    event_id: crypto.randomUUID(),
    ...fields,
    previous_event_hash: lastEventHash(p.log),
  };
  e.event_hash = hash(canonical(e));
  fs.appendFileSync(p.log, canonical(e) + '\n', { encoding: 'utf8', mode: 0o600, flag: 'a' });
  try { fs.chmodSync(p.log, 0o600); } catch (_) { /* best effort */ }
  return e;
}

// ---------------------------------------------------------------------------
// Document events
// ---------------------------------------------------------------------------

/** Capture buffer state synchronously, before any await can let it change. */
function snapshotOf(doc) {
  const text = doc.getText();
  return { text, digest: hash(text), version: doc.version, dirty: doc.isDirty };
}

function record(doc, type, metadata = {}, snap = snapshotOf(doc)) {
  if (!enabled || !eligible(doc)) return;
  const key = doc.uri.toString();
  if (!prevTexts.has(key)) prevTexts.set(key, snap.text);
  const prior = lastHashes.get(key) || null;
  if (prior === snap.digest && type !== 'document_opened') return;
  const e = {
    event_type: type,
    evidence_class: 'editor_observed',
    path: rel(doc),
    ...sourceFields(doc),
    document_version: snap.version,
    buffer_sha256: snap.digest,
    previous_buffer_sha256: prior,
    is_dirty: snap.dirty,
    character_count: snap.text.length,
    ...metadata,
    content_recorded: false,
    interpretation: 'Observed editor buffer state; does not identify who or what produced the text.',
  };
  if (cfg().get('storeBufferSnapshots', false)) {
    const p = paths();
    fs.mkdirSync(p.snapshots, { recursive: true, mode: 0o700 });
    const dest = path.join(p.snapshots, snap.digest + '.txt');
    if (!fs.existsSync(dest)) fs.writeFileSync(dest, snap.text, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    e.snapshot = path.relative(p.dir, dest);
    e.content_recorded = true;
  }
  append(e);
  lastHashes.set(key, snap.digest);
}

async function onChange(e) {
  if (!enabled || !eligible(e.document) || !e.contentChanges.length) return;
  const snap = snapshotOf(e.document);
  const isUndoRedo = e.reason === vscode.TextDocumentChangeReason.Undo || e.reason === vscode.TextDocumentChangeReason.Redo;
  const key = e.document.uri.toString();
  const before = prevTexts.has(key) ? prevTexts.get(key) : null;
  prevTexts.set(key, snap.text);
  let ranges = e.contentChanges.map((c) => classifyChange(c, { isUndoRedo }));
  const auto = cfg().get('autoAttributeAI', true);
  const candidates = !isUndoRedo && e.contentChanges.some((c) => c.text.length >= 20);
  if ((auto || cfg().get('matchClipboardOnBulkInsert', false)) && candidates) {
    let clip = null;
    try { clip = await vscode.env.clipboard.readText(); } catch (_) { clip = null; }
    // The clipboard is compared in memory only; its text is never stored.
    const norm = (t) => t.replace(/\r\n/g, '\n').trim();
    const c = clip === null ? '' : norm(clip);
    const pasted = e.contentChanges.map((ch) => c.length > 0 && norm(ch.text) === c);
    ranges = e.contentChanges.map((ch, i) => classifyChange(ch, { isUndoRedo, clipboardMatch: clip === null ? null : pasted[i] }));
    if (auto) {
      const source = pasted.some(Boolean) ? await clipboardSource() : null;
      const activeAi = activeAiTools();
      let known = null; // shingles of all open tracked documents before this change, built lazily
      for (let i = 0; i < e.contentChanges.length; i++) {
        const ch = e.contentChanges[i];
        if (ch.text.length < 20) continue;
        const ins = shingles(ch.text);
        let internal = 0;
        if (pasted[i] && ins.length) {
          if (!known) {
            known = new Set(before === null ? [] : shingles(before)); // no earlier text seen: cannot be an internal move within this document
            for (const d of vscode.workspace.textDocuments) if (d.uri.toString() !== key && eligible(d)) for (const h of shingles(prevTexts.get(d.uri.toString()) || d.getText())) known.add(h);
          }
          internal = overlapShare(ins, known);
        }
        const a = attributeInsert({ text: ch.text, rangeLength: ch.rangeLength, isUndoRedo, matchesClipboard: pasted[i], internalOverlap: internal, source, activeAiTools: activeAi });
        if (!a) continue;
        const { fingerprint, ...fields } = a;
        Object.assign(ranges[i], fields);
        if (fingerprint) ranges[i].text_shingles = ins;
      }
    }
  }
  const shapes = {};
  for (const r of ranges) shapes[r.shape] = (shapes[r.shape] || 0) + 1;
  record(e.document, snap.dirty ? 'unsaved_buffer_changed' : 'document_changed', {
    change_count: e.contentChanges.length,
    change_shapes: shapes,
    changed_ranges: ranges,
    classification_note: 'Edit shape (typed / small_insert / bulk_insert / deletion / undo_redo) plus, where determinable, attribution (ai_chat_paste / ai_completion_likely / external_paste_unknown / web_paste / internal_move). text_shingles are SHA-256 prefixes of 8-word windows, not text.',
  }, snap);
}

/** Active AI assistants in this editor (presence, used only to qualify likely inline completions). */
function activeAiTools() {
  const tools = [];
  const app = vscode.env.appName || '';
  if (/cursor/i.test(app)) tools.push('cursor');
  if (/windsurf/i.test(app)) tools.push('windsurf');
  for (const [id, tool] of Object.entries(AI_EXTENSIONS)) {
    const ext = vscode.extensions.getExtension(id);
    if (ext && ext.isActive) tools.push(tool);
  }
  return [...new Set(tools)];
}

// JXA reads the source URL Chromium-based browsers (Chrome, Edge, Brave, Arc) attach to copied
// content, and the nspasteboard.org source-app convention. Only the host / bundle id is kept.
const JXA_SOURCE = "ObjC.import('AppKit');var pb=$.NSPasteboard.generalPasteboard;" +
  "function g(t){var s=ObjC.unwrap(pb.stringForType(t));return s?String(s):''}" +
  "JSON.stringify({url:g('org.chromium.source-url'),app:g('org.nspasteboard.source')})";

function clipboardSource() {
  if (process.platform !== 'darwin') return Promise.resolve(null);
  return new Promise((resolve) => {
    execFile('osascript', ['-l', 'JavaScript', '-e', JXA_SOURCE], { timeout: 1500 }, (err, out) => {
      if (err) return resolve(null);
      try {
        const v = JSON.parse(String(out).trim());
        resolve(aiSourceOf(v.url || null, v.app || null));
      } catch (_) { resolve(null); }
    });
  });
}

function recordTexAuthorship(doc, trigger) {
  if (!enabled || !eligible(doc) || !cfg().get('recordTexAuthorship', true)) return;
  const name = isOverleaf(doc) ? doc.uri.path : doc.uri.fsPath;
  if (path.extname(name).toLowerCase() !== '.tex') return;
  const text = doc.getText();
  const summary = texAuthorshipSummary(text);
  const anyMarkers = Object.values(summary.passages).some((n) => n > 0) || summary.marker_problems > 0;
  const key = doc.uri.toString();
  const fingerprint = canonical(summary);
  if (lastTexSummaries.get(key) === fingerprint) return;
  const seenBefore = lastTexSummaries.has(key);
  lastTexSummaries.set(key, fingerprint);
  if (!anyMarkers && !seenBefore) return; // nothing declared yet: stay quiet
  append({
    event_type: 'tex_authorship_summary',
    evidence_class: 'self_declared',
    path: rel(doc),
    ...sourceFields(doc),
    trigger,
    buffer_sha256: hash(text),
    ...summary,
    content_recorded: false,
    interpretation: 'Counts of passages the writer declared with TeX Authorship markers. Self-declaration, not detection; undeclared AI text is not visible here.',
  });
}

// ---------------------------------------------------------------------------
// Editor environment: AI assistants and companion extensions (presence only)
// ---------------------------------------------------------------------------

function environmentSnapshot() {
  const ai = [];
  for (const [id, tool] of Object.entries(AI_EXTENSIONS)) {
    const ext = vscode.extensions.getExtension(id);
    if (ext) ai.push({ id, tool, active: ext.isActive, version: ext.packageJSON ? ext.packageJSON.version : null });
  }
  const companions = [];
  for (const [id, name] of Object.entries(COMPANIONS)) {
    const ext = vscode.extensions.getExtension(id);
    companions.push({ id, name, installed: Boolean(ext), active: Boolean(ext && ext.isActive), version: ext && ext.packageJSON ? ext.packageJSON.version : null });
  }
  const app = vscode.env.appName;
  const builtIn = /cursor/i.test(app) ? 'cursor' : /windsurf/i.test(app) ? 'windsurf' : null;
  return { editor_app: app, editor_builtin_ai: builtIn, ai_extensions_installed: ai, companion_extensions: companions, overleaf_workspace_open: hasOverleafWorkspace() };
}

function recordEnvironment(trigger) {
  if (!enabled || !root()) return;
  const env = environmentSnapshot();
  const fingerprint = root() + '\n' + canonical(env); // re-record when the evidence location changes
  if (fingerprint === lastEnvironment) return;
  lastEnvironment = fingerprint;
  append({
    event_type: 'editor_environment_observed',
    evidence_class: 'environment_observed',
    trigger,
    ...env,
    interpretation: 'Installed/active extensions at this time. Presence of an AI assistant is not evidence that it was used.',
  });
}

// ---------------------------------------------------------------------------
// One-stop installer consent, status bar and report
// ---------------------------------------------------------------------------

/** install.sh writes .writing-provenance/consent.json after the user agrees once in the terminal. */
function installerConsent() {
  if (!hasLocalWorkspace()) return null;
  const file = path.join(root(), DIR, CONSENT);
  try {
    const c = JSON.parse(fs.readFileSync(file, 'utf8'));
    return c && c.schema === 'writing-provenance-consent/v1' && c.vscode_tracking === true ? c : null;
  } catch (_) { return null; }
}

function updateStatus() {
  if (!statusItem) return;
  if (enabled) {
    statusItem.text = '$(record) Provenance';
    statusItem.tooltip = 'Writing Provenance is recording locally (nothing is uploaded). Click to generate and open the evidence report.';
    statusItem.command = 'writingProvenance.generateReport';
  } else {
    statusItem.text = '$(circle-slash) Provenance off';
    statusItem.tooltip = 'Writing Provenance is not recording in this workspace. Click to enable.';
    statusItem.command = 'writingProvenance.enable';
  }
  if (root()) statusItem.show(); else statusItem.hide();
}

async function generateReport() {
  if (!hasLocalWorkspace()) return void vscode.window.showWarningMessage('Open the research project folder (not an Overleaf remote workspace) to generate the report.');
  const r = root();
  const script = path.join(r, 'scripts', 'analyze_research_evidence.py');
  if (!fs.existsSync(script)) return void vscode.window.showWarningMessage('The report scripts are not installed in this project. Run install.sh from research-activity-logger once.');
  const report = path.join(r, REPORT_DIR, 'research-evidence-report.md');
  await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: 'Generating research evidence report…' }, () => new Promise((resolve) => {
    execFile(cfg().get('pythonPath', 'python3'), [script, '--output-dir', REPORT_DIR], { cwd: r, timeout: 300000 }, (err, _out, stderr) => {
      if (err) vscode.window.showErrorMessage('Report generation failed: ' + (stderr || err.message).toString().slice(0, 300));
      resolve();
    });
  }));
  if (fs.existsSync(report)) await vscode.commands.executeCommand('markdown.showPreview', vscode.Uri.file(report));
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

async function enable() {
  if (!root()) return void vscode.window.showWarningMessage('Open a workspace folder before enabling tracking.');
  const a = await vscode.window.showWarningMessage(
    'Enable local editor tracking? Records paths, timestamps, buffer hashes, version numbers, edit shapes (typed / bulk insert / deletion), TeX Authorship declaration counts and which AI/companion extensions are installed, in .writing-provenance/. Unsaved text is hashed but not stored by default. No data is uploaded. This is not keystroke logging and cannot automatically observe AI chats.',
    { modal: true }, 'Enable tracking');
  if (a !== 'Enable tracking') return;
  enabled = true;
  await extensionContext.workspaceState.update('trackingEnabled', true);
  await extensionContext.workspaceState.update('enabledBy', 'user');
  baseline();
  updateStatus();
  vscode.window.showInformationMessage('Writing Provenance enabled for this VS Code window. Logs stay local: ' + paths().dir);
}

async function disable() {
  enabled = false;
  await extensionContext.workspaceState.update('trackingEnabled', false);
  await extensionContext.workspaceState.update('enabledBy', 'user');
  updateStatus();
  vscode.window.showInformationMessage('Writing Provenance disabled.');
}

async function initialize() {
  const r = root();
  if (!r) return void vscode.window.showWarningMessage('Open a research workspace folder first.');
  if (hasLocalWorkspace()) {
    if (!fs.existsSync(path.join(r, '.git'))) return void vscode.window.showWarningMessage('Initialize this folder as a Git repository first; provenance setup will not do that automatically.');
    const ignore = path.join(r, '.gitignore');
    const body = fs.existsSync(ignore) ? fs.readFileSync(ignore, 'utf8') : '';
    if (!body.split(/\r?\n/).includes('.writing-provenance/')) {
      fs.appendFileSync(ignore, (body && !body.endsWith('\n') ? '\n' : '') + '\n# Private local research provenance\n.writing-provenance/\n', { encoding: 'utf8', mode: 0o600 });
    }
  }
  const choice = await vscode.window.showWarningMessage(
    'Initialize local provenance for this workspace? For local folders this adds .writing-provenance/ to .gitignore. Editor metadata capture starts after a second explicit confirmation. No document text is stored by default and nothing is uploaded.',
    { modal: true }, 'Continue');
  if (choice === 'Continue') await enable();
}

function verify() {
  let p;
  try { p = paths(); } catch (e) { return void vscode.window.showErrorMessage(e.message); }
  if (!fs.existsSync(p.log)) return void vscode.window.showInformationMessage('No provenance log exists yet.');
  const lines = fs.readFileSync(p.log, 'utf8').split('\n').filter(Boolean);
  let prev = ZERO;
  for (let i = 0; i < lines.length; i++) {
    let e;
    try { e = JSON.parse(lines[i]); } catch (_) { return void vscode.window.showErrorMessage('Invalid JSON on line ' + (i + 1)); }
    const stored = e.event_hash;
    const copy = { ...e };
    delete copy.event_hash;
    if (e.previous_event_hash !== prev || hash(canonical(copy)) !== stored) {
      return void vscode.window.showErrorMessage('Hash-chain verification failed at line ' + (i + 1) + '.');
    }
    prev = stored;
  }
  vscode.window.showInformationMessage('Hash chain valid for ' + lines.length + ' events. A local user can rewrite and re-hash the entire log; externally anchor the final hash for stronger evidence.');
}

function status() {
  let where = '';
  try { where = ' Log: ' + paths().log; } catch (_) { /* no root */ }
  vscode.window.showInformationMessage('Writing Provenance is ' + (enabled ? 'ENABLED' : 'DISABLED') + '. Logs are local; no raw document text is stored by default.' + where);
}

async function integrations() {
  const env = environmentSnapshot();
  const lines = env.companion_extensions.map((c) => `${c.name}: ${c.installed ? (c.active ? 'active' : 'installed') : 'not installed'}`);
  const ai = env.ai_extensions_installed.map((x) => x.tool).concat(env.editor_builtin_ai ? [env.editor_builtin_ai] : []);
  const missing = env.companion_extensions.filter((c) => !c.installed);
  const msg = 'Companions: ' + lines.join('; ') + '. AI assistants present: ' + (ai.length ? ai.join(', ') : 'none detected') + '.';
  const pick = await vscode.window.showInformationMessage(msg, ...(missing.length ? ['Show missing companions'] : []));
  if (pick) await vscode.commands.executeCommand('workbench.extensions.search', missing.map((c) => '@id:' + c.id).join(' '));
}

function baseline() {
  recordEnvironment('baseline');
  vscode.workspace.textDocuments.forEach((d) => { record(d, 'opened_or_baseline'); recordTexAuthorship(d, 'baseline'); });
}

async function activate(context) {
  extensionContext = context;
  enabled = context.workspaceState.get('trackingEnabled', false);
  context.subscriptions.push(
    vscode.commands.registerCommand('writingProvenance.initialize', initialize),
    vscode.commands.registerCommand('writingProvenance.enable', enable),
    vscode.commands.registerCommand('writingProvenance.disable', disable),
    vscode.commands.registerCommand('writingProvenance.verifyLog', verify),
    vscode.commands.registerCommand('writingProvenance.status', status),
    vscode.commands.registerCommand('writingProvenance.integrations', integrations),
    vscode.commands.registerCommand('writingProvenance.generateReport', generateReport),
    vscode.workspace.onDidChangeTextDocument((e) => { onChange(e).catch(() => { /* never break editing */ }); }),
    vscode.workspace.onDidSaveTextDocument((d) => { record(d, 'document_saved'); recordTexAuthorship(d, 'save'); }),
    vscode.workspace.onDidOpenTextDocument((d) => { record(d, 'document_opened'); recordTexAuthorship(d, 'open'); }),
    vscode.workspace.onDidCloseTextDocument((d) => {
      if (enabled && eligible(d)) {
        append({ event_type: 'document_closed', evidence_class: 'editor_observed', path: rel(d), ...sourceFields(d), buffer_sha256: hash(d.getText()), is_dirty: d.isDirty, interpretation: 'Close event observed; unsaved content may be lost.' });
      }
      lastHashes.delete(d.uri.toString());
      lastTexSummaries.delete(d.uri.toString());
      prevTexts.delete(d.uri.toString());
    }),
    vscode.extensions.onDidChange(() => recordEnvironment('extensions_changed')),
  );
  // One-stop install: the terminal installer recorded consent, so start without a Command Palette step.
  // An explicit Disable from the user is respected; removing the consent file (uninstall) stops installer-enabled tracking.
  const by = context.workspaceState.get('enabledBy', null);
  const consent = installerConsent();
  if (!enabled && consent && by !== 'user') {
    enabled = true;
    await context.workspaceState.update('trackingEnabled', true);
    await context.workspaceState.update('enabledBy', 'installer');
    append({ event_type: 'tracking_enabled', evidence_class: 'editor_observed', source: 'installer_consent', consent_granted_at_utc: consent.granted_at_utc || null, interpretation: 'Tracking started automatically because the one-stop installer recorded the user\'s consent for this project.' });
  } else if (enabled && !consent && by === 'installer') {
    enabled = false;
    await context.workspaceState.update('trackingEnabled', false);
  }
  statusItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  context.subscriptions.push(statusItem);
  updateStatus();
  if (enabled) baseline();
}

function deactivate() { enabled = false; }

module.exports = { activate, deactivate };
