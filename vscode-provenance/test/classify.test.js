'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { classifyChange, declaredKinds, texAuthorshipSummary, overleafPath } = require('../classify');

test('typing one character is typed', () => {
  assert.strictEqual(classifyChange({ text: 'a', rangeLength: 0 }).shape, 'typed');
});

test('deletion and undo are recognised', () => {
  assert.strictEqual(classifyChange({ text: '', rangeLength: 5 }).shape, 'deletion');
  assert.strictEqual(classifyChange({ text: 'abc\ndef\nghi', rangeLength: 0 }, { isUndoRedo: true }).shape, 'undo_redo');
});

test('multi-line or long inserts are bulk; clipboard match only on bulk', () => {
  const multi = classifyChange({ text: 'a\nb\nc', rangeLength: 0 }, { clipboardMatch: true });
  assert.strictEqual(multi.shape, 'bulk_insert');
  assert.strictEqual(multi.matches_clipboard, true);
  assert.strictEqual(classifyChange({ text: 'x'.repeat(80), rangeLength: 0 }).shape, 'bulk_insert');
  const small = classifyChange({ text: 'hello', rangeLength: 0 }, { clipboardMatch: true });
  assert.strictEqual(small.shape, 'small_insert');
  assert.strictEqual(small.matches_clipboard, undefined);
});

test('TeX Authorship paste-as markers are detected in inserted text', () => {
  const text = '%[&AI: Claude]\nGenerated sentence.\n%[/&AI: Claude]\n';
  assert.deepStrictEqual(declaredKinds(text), ['ai']);
  assert.deepStrictEqual(classifyChange({ text, rangeLength: 0 }).declared_authorship, ['ai']);
});

test('summary counts declared passages, labels and reviews', () => {
  const doc = [
    '\\section{Intro}',
    'My own words here.',
    '%[&AI: Claude]',
    '% authorship-review: {"version":1,"status":"reviewed","by":"Me","color":"#112233","hash":"' + 'a'.repeat(64) + '"}',
    'AI words.',
    '%[/&AI: Claude]',
    '%[*Reference]',
    'Quoted.',
    '%[/*Reference]',
    '%[&AI: ChatGPT]',
    'More AI.',
    '%[/&AI: ChatGPT]',
  ].join('\n');
  const s = texAuthorshipSummary(doc);
  assert.deepStrictEqual(s.passages, { ai: 2, human_coauthor: 0, reference: 1 });
  assert.deepStrictEqual(s.ai_tool_labels, { 'AI: Claude': 1, 'AI: ChatGPT': 1 });
  assert.deepStrictEqual(s.ai_review_status, { reviewed: 1, revised: 0, unreviewed: 1 });
  assert.strictEqual(s.marker_problems, 0);
  assert.ok(s.declared_characters.ai > 0 && s.declared_characters.owner > 0);
});

test('unclosed passages are reported as problems', () => {
  assert.strictEqual(texAuthorshipSummary('%[&AI: Claude]\ntext').marker_problems, 1);
});

test('overleaf workshop paths drop the leading slash and keep the project name', () => {
  assert.strictEqual(overleafPath('/My Paper/sections/intro.tex'), 'overleaf:My Paper/sections/intro.tex');
});

const { aiSourceOf, attributeInsert, shingles, overlapShare } = require('../classify');
const PARA = 'Dual gradient matching aligns the gradients of the selected subset with the full set.';

test('AI chat sources are recognised by host, path and app; only the host is kept', () => {
  assert.deepStrictEqual(aiSourceOf('https://chatgpt.com/c/123?x=1', null), { host: 'chatgpt.com', app: null, tool: 'ChatGPT' });
  assert.strictEqual(aiSourceOf('https://www.perplexity.ai/search/x', null).tool, 'Perplexity');
  assert.strictEqual(aiSourceOf('https://huggingface.co/chat/abc', null).tool, 'HuggingChat');
  assert.strictEqual(aiSourceOf('https://huggingface.co/papers', null).tool, null);
  assert.strictEqual(aiSourceOf(null, 'com.anthropic.claudefordesktop').tool, 'Claude');
  assert.strictEqual(aiSourceOf(null, null), null);
});

test('pastes are attributed by source, internal moves are ignored', () => {
  const base = { text: PARA, rangeLength: 0, isUndoRedo: false, matchesClipboard: true, internalOverlap: 0, activeAiTools: [] };
  assert.strictEqual(attributeInsert({ ...base, source: aiSourceOf('https://claude.ai/chat/1') }).attribution, 'ai_chat_paste');
  assert.strictEqual(attributeInsert({ ...base, source: aiSourceOf('https://arxiv.org/abs/1') }).attribution, 'web_paste');
  assert.strictEqual(attributeInsert({ ...base, source: null }).attribution, 'external_paste_unknown');
  assert.strictEqual(attributeInsert({ ...base, source: aiSourceOf('https://claude.ai/x'), internalOverlap: 0.9 }).attribution, 'internal_move');
  assert.strictEqual(attributeInsert({ ...base, isUndoRedo: true, source: null }), null);
});

test('inline completions need an active AI tool, a block insert and no large replaced range', () => {
  const block = PARA + '\n' + PARA + '\n';
  const base = { text: block, rangeLength: 0, isUndoRedo: false, matchesClipboard: false, internalOverlap: 0, source: null };
  assert.strictEqual(attributeInsert({ ...base, activeAiTools: ['copilot'] }).attribution, 'ai_completion_likely');
  assert.strictEqual(attributeInsert({ ...base, activeAiTools: [] }), null);
  assert.strictEqual(attributeInsert({ ...base, activeAiTools: ['copilot'], rangeLength: 500 }), null); // formatter / reload
});

test('overlap share', () => {
  const s = shingles(PARA);
  assert.strictEqual(overlapShare(s, new Set(s)), 1);
  assert.strictEqual(overlapShare(s, new Set()), 0);
});
