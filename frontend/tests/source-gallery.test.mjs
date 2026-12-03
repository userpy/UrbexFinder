import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const compiled = ts.transpileModule(
  readFileSync(new URL("../src/widgets/place-detail/gallery.tsx", import.meta.url), "utf8"),
  { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS } },
).outputText;
const loaded = { exports: {} };
new Function("module", "exports", "require", compiled)(loaded, loaded.exports, (name) => {
  if (name === "./stored-image") return { StoredImage: ({ src, alt }) => React.createElement("img", { src, alt }) };
  if (name === "./delete-photo") return { DeletePhoto: () => null };
  if (name === "@/shared/ui/button") return { Button: (props) => React.createElement("button", props) };
  if (name === "./telegram-photo") return { PlacePhoto: ({ id }) => React.createElement("img", { src: `/api/photos/${id}/content` }) };
  return require(name);
});
const { PhotoGallery } = loaded.exports;

test("Instagram photos show the source icon and original publication link", () => {
  const html = renderToStaticMarkup(React.createElement(PhotoGallery, {
    photos: [], name: "Завод", onDeleted: () => {},
    sourcePhotos: [{ image_url: `/api/source-images/${"b".repeat(64)}`,
      source_url: "https://www.instagram.com/p/AbC123/", title: "Фото · Instagram" }],
  }));
  assert.match(html, /Фото · Instagram/);
  assert.match(html, /lucide-instagram/);
  assert.match(html, /href="https:\/\/www.instagram.com\/p\/AbC123\/"/);
});

test("cache photos populate the main gallery, retain attribution and cannot be deleted as uploads", () => {
  const html = renderToStaticMarkup(React.createElement(PhotoGallery, {
    photos: [], name: "Не называя их…", canDelete: () => true, onDeleted: () => {},
    sourcePhotos: [1, 2, 3, 4].map((id) => ({
      image_url: `/api/source-images/${String(id).repeat(64)}`,
      source_url: "https://geocaching.su/cache/18398", title: "Фото тайника",
    })),
  }));
  assert.match(html, /4 фото/);
  assert.match(html, /src="\/api\/source-images\/1{64}"/);
  assert.match(html, /href="https:\/\/geocaching.su\/cache\/18398"/);
  assert.match(html, /Фото · Geocaching/);
  assert.doesNotMatch(html, /Удалить фото|Фотографии пока не добавлены/);
});

test("source failures are shown separately from an empty gallery", () => {
  const html = renderToStaticMarkup(React.createElement(PhotoGallery, {
    photos: [], name: "Тайник", onDeleted: () => {}, sourceStatus: "Фото источника временно недоступны",
  }));
  assert.match(html, /Фото источника временно недоступны/);
  assert.doesNotMatch(html, /Фотографии пока не добавлены/);
});


test("estate source photos retain Podmoskovnye attribution", () => {
  const html = renderToStaticMarkup(React.createElement(PhotoGallery, {
    photos: [], name: "Шилля усадьба", onDeleted: () => {},
    sourcePhotos: [{image_url: "https://podmoskovnye.ru/images/stories/photos/yaroslavskaya/shill/photo.jpg",
      source_url: "https://podmoskovnye.ru/usadba/example", title: "Шилля усадьба"}],
  }));
  assert.match(html, /Фото · Подмосковные/);
  assert.doesNotMatch(html, /Geocaching|Удалить фото/);
});

test("open-license source photos display author and license attribution", () => {
  const html = renderToStaticMarkup(React.createElement(PhotoGallery, {
    photos: [], name: "Аэродром Ермолино", onDeleted: () => {},
    sourcePhotos: [{
      image_url: `/api/source-images/${"a".repeat(64)}`,
      source_url: "https://ru.wikipedia.org/wiki/Ермолино_(аэродром)",
      title: "Площадь перед КПП аэродрома Ермолино",
      attribution: "Wikimedia Commons · Apetrov09703 · CC BY-SA 4.0",
    }],
  }));
  assert.match(html, /Wikimedia Commons · Apetrov09703 · CC BY-SA 4\.0/);
});
