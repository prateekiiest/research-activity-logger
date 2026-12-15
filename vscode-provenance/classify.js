'use strict';
// Pure helpers for the Writing Provenance extension. No `vscode` import, so
// they can be unit-tested with plain Node (see test/classify.test.js).

/**
 * A single change inserting at least this many line breaks, or this many
 * characters, is recorded as a bulk insert. Thresholds follow the convention
 * used by inlinr / WakaTime AI line-change heuristics. A bulk insert is a
 * *shape*, not an authorship judgement: pastes, snippets, formatters,
 * find/replace and AI completions all produce bulk inserts.
 */
const BULK_MIN_LINES = 2;
const BULK_MIN_CHARS = 80;

const TEX_MARKER_RE = /^\s*%\[(\/?)([@&*])([^\]\r\n]+)\]\s*$/;
const TEX_REVIEW_RE = /^\s*%\s*authorship-review:\s*(.*)$/;
// Commands whose arguments are keys/names, not prose (mirrors the Python auditor).
const KEY_ARG_RE = /\\(?:documentclass|usepackage|RequirePackage|begin|end|label|ref|eqref|autoref|cref|Cref|cite[a-zA-Z]*|nocite|input|include|includegraphics|bibliography|bibliographystyle|addbibresource|url|href)\*?(?:\[[^\]]*\])*(?:\{[^}]*\})?/g;
const TEX_KINDS = { '&': 'ai', '@': 'human_coauthor', '*': 'reference' };

/** Known AI-assistant extensions. Presence is recorded, never usage. */
const AI_EXTENSIONS = {
  'github.copilot': 'copilot',
  'github.copilot-chat': 'copilot-chat',
  'anthropic.claude-code': 'claude-code',
  'openai.chatgpt': 'openai-codex',
  'google.geminicodeassist': 'gemini-code-assist',
  'codeium.codeium': 'codeium',
  'continue.continue': 'continue',
  'saoudrizwan.claude-dev': 'cline',
  'rooveterinaryinc.roo-cline': 'roo-code',
  'tabnine.tabnine-vscode': 'tabnine',
  'amazonwebservices.amazon-q-vscode': 'amazon-q',
  'sourcegraph.cody-ai': 'cody',
};

/** Companion extensions this package integrates with. */
const COMPANIONS = {
  'odv-hu.tex-authorship': 'tex-authorship',
  'inlinr.inlinr-vscode': 'inlinr',
  'iamhyc.overleaf-workshop': 'overleaf-workshop',
};

function countLineBreaks(text) {
  let n = 0;
  for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) n++;
  return n;
}

/** Which TeX Authorship kinds a piece of inserted text declares via markers. */
function declaredKinds(text) {
  const kinds = new Set();
  for (const line of text.split(/\r?\n/)) {
    const m = TEX_MARKER_RE.exec(line);
    if (m && m[1] !== '/') kinds.add(TEX_KINDS[m[2]]);
  }
  return [...kinds].sort();
}

/**
 * Classify one content change by shape.
 * @param {{text: string, rangeLength: number}} change
 * @param {{isUndoRedo?: boolean, clipboardMatch?: boolean|null}} ctx
 */
function classifyChange(change, ctx = {}) {
  const inserted = change.text.length;
  const lines = countLineBreaks(change.text);
  let shape;
  if (ctx.isUndoRedo) shape = 'undo_redo';
  else if (inserted === 0) shape = change.rangeLength > 0 ? 'deletion' : 'no_op';
  else if (lines >= BULK_MIN_LINES || inserted >= BULK_MIN_CHARS) shape = 'bulk_insert';
  else if (inserted <= 2 && change.rangeLength <= 2) shape = 'typed';
  else shape = 'small_insert';
  const out = {
    shape,
    range_length: change.rangeLength,
    inserted_characters: inserted,
    inserted_line_breaks: lines,
  };
  if (shape === 'bulk_insert' && typeof ctx.clipboardMatch === 'boolean') out.matches_clipboard = ctx.clipboardMatch;
  if (inserted) {
    const kinds = declaredKinds(change.text);
    if (kinds.length) out.declared_authorship = kinds;
  }
  return out;
}

function stripComment(line) {
  let prev = '';
  for (let i = 0; i < line.length; i++) {
    if (line[i] === '%' && prev !== '\\') return line.slice(0, i);
    prev = line[i];
  }
  return line;
}

/**
 * Count characters per declared TeX Authorship kind in a LaTeX buffer.
 * Mirrors scripts/tex_authorship_audit.py (character counts only).
 */
function texAuthorshipSummary(text) {
  const chars = { owner: 0, ai: 0, human_coauthor: 0, reference: 0 };
  const passages = { ai: 0, human_coauthor: 0, reference: 0 };
  const aiLabels = {};
  const review = { reviewed: 0, revised: 0, unreviewed: 0 };
  let problems = 0;
  const stack = [];
  let pendingReview = null;
  for (const line of text.split(/\r?\n/)) {
    const m = TEX_MARKER_RE.exec(line);
    if (m) {
      const close = m[1] === '/';
      const label = m[3].trim();
      const key = m[2] + label;
      if (!close) {
        const kind = TEX_KINDS[m[2]];
        const entry = { key, kind, reviewed: null };
        stack.push(entry);
        passages[kind]++;
        if (kind === 'ai') { aiLabels[label] = (aiLabels[label] || 0) + 1; pendingReview = entry; }
        continue;
      }
      let idx = -1;
      for (let s = stack.length - 1; s >= 0; s--) if (stack[s].key === key) { idx = s; break; }
      if (idx === -1) { problems++; continue; }
      problems += stack.length - 1 - idx;
      if (stack[idx].kind === 'ai') review[stack[idx].reviewed || 'unreviewed']++;
      stack.length = idx;
      pendingReview = null;
      continue;
    }
    const r = TEX_REVIEW_RE.exec(line);
    if (r) {
      let status = null;
      try { const d = JSON.parse(r[1]); if (d && d.version === 1) status = d.status; } catch (_) { /* invalid */ }
      if (pendingReview && (status === 'reviewed' || status === 'revised')) pendingReview.reviewed = status;
      else problems++;
      pendingReview = null;
      continue;
    }
    if (/^\s*%\s*authorship-source:/.test(line)) continue;
    pendingReview = null;
    const kind = stack.length ? stack[stack.length - 1].kind : 'owner';
    const body = stripComment(line).replace(KEY_ARG_RE, ' ').replace(/\\[A-Za-z@]+\*?/g, ' ');
    let c = 0;
    for (const ch of body) if (!/\s/.test(ch) && ch !== '{' && ch !== '}') c++;
    chars[kind] += c;
  }
  for (const open of stack) {
    problems++;
    if (open.kind === 'ai') review[open.reviewed || 'unreviewed']++;
  }
  const total = chars.owner + chars.ai + chars.human_coauthor + chars.reference;
  return {
    declared_characters: chars,
    declared_ai_character_share: total ? Math.round((chars.ai / total) * 10000) / 10000 : null,
    passages,
    ai_tool_labels: aiLabels,
    ai_review_status: review,
    marker_problems: problems,
  };
}

/** Relative path for an Overleaf Workshop URI path: "/<project>/<file>" -> "overleaf:<project>/<file>". */
function overleafPath(uriPath) {
  return 'overleaf:' + uriPath.replace(/^\/+/, '');
}

module.exports = {
  BULK_MIN_LINES,
  BULK_MIN_CHARS,
  AI_EXTENSIONS,
  COMPANIONS,
  classifyChange,
  declaredKinds,
  texAuthorshipSummary,
  overleafPath,
};
