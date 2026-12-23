import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const source = readFileSync(new URL("../src/widgets/place-detail/timeline.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS },
}).outputText;
const loaded = { exports: {} };
new Function("module", "exports", "require", compiled)(loaded, loaded.exports, createRequire(import.meta.url));
const { PlaceTimeline } = loaded.exports;
const observation = {
  id: "wikimapia.org:1919850:comment:1", title: "Упоминание закрытия",
  excerpt: "Сейчас закрыт, вероятно на ремонт.", author: "Hey! (гость)",
  source_url: "https://wikimapia.org/1919850/ru/#comment-1",
  source_title: "Дом культуры «Медик»", evidence_type: "comment",
  date: "2021", date_basis: "comment_age",
};

test("closure comments show attribution and uncertainty without inventing a timeline date", () => {
  const html = renderToStaticMarkup(createElement(PlaceTimeline, { events: [], observations: [observation] }));
  assert.match(html, /Сообщения посетителей/);
  assert.match(html, /Возраст комментария даёт примерный год публикации, а не дату закрытия/);
  assert.match(html, /Hey! \(гость\)/);
  assert.match(html, /Сейчас закрыт, вероятно на ремонт\./);
  assert.match(html, /Комментарий опубликован примерно в 2021 году\./);
  assert.match(html, /href="https:\/\/wikimapia.org\/1919850\/ru\/#comment-1"/);
  assert.doesNotMatch(html, /<time|Хронология места|пока нет событий/);
});

test("dated history and comments render separately and legacy empty history still works", () => {
  const html = renderToStaticMarkup(createElement(PlaceTimeline, {
    events: [{ id: "built", date: "1962", date_start: "1962-01-01", precision: "year",
      title: "Строительство", excerpt: "Построено в 1962 году.", sources: [] }],
    observations: [observation],
  }));
  assert.match(html, /<time>1962<\/time>/);
  assert.ok(html.indexOf("</ol>") < html.indexOf('aria-label="Сообщения посетителей"'));
  assert.match(renderToStaticMarkup(createElement(PlaceTimeline, { events: [] })), /пока нет событий/);
});

test("dated visitor reports appear in chronology with explicit comment attribution", () => {
  const html = renderToStaticMarkup(createElement(PlaceTimeline, {
    events: [
      { id: "visit", date: "1997", date_start: "1997-01-01", precision: "year",
        title: "Воспоминание о посещении", excerpt: "В 1997 году отдыхал там.",
        evidence_type: "comment", author: "Михаил (гость)",
        sources: [{ url: "https://wikimapia.org/6945798/ru/#comment-4", title: "Огонёк" }] },
      { id: "condition", date: "20.05.2020", date_start: "2020-05-20", precision: "day",
        title: "Состояние на момент посещения", excerpt: "20.05.2020 Остовы зданий. Крыш нет.",
        evidence_type: "comment", author: "MAKAROVVV", sources: [] },
      { id: "comment-age", date: "2021", date_start: "2021-01-01", date_end: "2021-12-31",
        precision: "year", approximate: true, date_basis: "comment_age",
        title: "Воспоминание о посещении", excerpt: "Было здорово оказаться там.",
        evidence_type: "comment", author: "Ivan Andreevich (guest)", sources: [] },
    ],
  }));
  assert.match(html, /aria-label="Хронология места"/);
  assert.match(html, /<time>1997<\/time>/);
  assert.match(html, /<time dateTime="2020-05-20">20.05.2020<\/time>/);
  assert.match(html, /По комментарию · Михаил \(гость\)/);
  assert.match(html, /По комментарию · MAKAROVVV/);
  assert.match(html, /Состояние на момент посещения/);
  assert.match(html, /Год публикации комментария — ориентировочный; дата посещения не указана/);
  assert.match(html, /#comment-4/);
  assert.doesNotMatch(html, /Дата закрытия/);
});
