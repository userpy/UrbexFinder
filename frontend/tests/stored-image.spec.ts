import { test, expect } from '@playwright/test';

test('Rubin gallery adds Urban3P after the cached Wikimapia gallery refreshes', async ({ page }) => {
  let requests = 0;
  await page.clock.install();
  const wiki = { image_url: '/api/source-images/' + 'a'.repeat(64),
    source_url: 'https://wikimapia.org/20633074', title: 'Фото Wikimapia' };
  const urban = { image_url: '/api/source-images/' + 'b'.repeat(64),
    source_url: 'https://urban3p.ru/object27273', title: 'Фото Urban3P' };
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/places/755') return route.fulfill({ json: {
      id: 755, name: 'Пионерский лагерь «Рубин»', latitude: 55.452506, longitude: 35.921388,
      description: '', category_id: 1, status: 'published',
    } });
    if (path === '/api/places/755/source-photos') {
      requests++;
      return route.fulfill({ json: { items: requests === 1 ? [wiki] : [wiki, urban],
        refreshing: requests === 1 } });
    }
    if (path.startsWith('/api/source-images/')) return route.fulfill({ contentType: 'image/png',
      body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64') });
    if (path === '/api/auth/me') return route.fulfill({ json: { user: null, csrf: null } });
    if (path === '/api/map') return route.fulfill({ json: { type: 'FeatureCollection', features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto('/?place=755');
  await expect(page.locator('.gallery-total')).toHaveText('1 фото');
  await page.clock.fastForward(3100);
  await expect(page.locator('.gallery-total')).toHaveText('2 фото');
  await page.getByRole('button', { name: 'Следующее фото' }).click();
  await expect(page.locator('.gallery-caption a').filter({ hasText: 'источник' })).toHaveAttribute('href', urban.source_url);
  await page.clock.fastForward(10000);
  expect(requests).toBe(2);
});

test('Wikimapia preview stays visible while original fails and upgrades when it recovers', async ({ page }) => {
  const full = '/api/source-images/' + 'b'.repeat(64);
  const thumb = '/api/source-images/' + 'c'.repeat(64);
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64');
  let recovered = false;
  let originalRequests = 0;
  let previewRequests = 0;
  let externalImages = 0;
  page.on('request', request => {
    if (request.resourceType() === 'image' && new URL(request.url()).hostname !== 'localhost') externalImages++;
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === full) {
      originalRequests++;
      return recovered ? route.fulfill({ contentType: 'image/png', body: png })
        : route.fulfill({ status: 503, body: 'Original unavailable' });
    }
    if (path === thumb) {
      previewRequests++;
      return previewRequests === 1 ? route.fulfill({ status: 503, body: 'Preview pending' })
        : route.fulfill({ contentType: 'image/png', body: png });
    }
    if (path === '/api/places/1') return route.fulfill({ json: {
      id: 1, name: 'РТЦ С-25', latitude: 56.145, longitude: 37.4074,
      description: '', category_id: 1, status: 'published',
    } });
    if (path === '/api/places/1/source-photos') return route.fulfill({ json: {
      items: [{ image_url: full, thumbnail_url: thumb, title: 'Фото',
        source_url: 'https://wikimapia.org/#show=/123/ru' }], total: 1,
    } });
    if (path === '/api/auth/me') return route.fulfill({ json: { user: null, csrf: null } });
    if (path === '/api/map') return route.fulfill({ json: { type: 'FeatureCollection', features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto('/?place=1');
  const preview = page.locator(`.gallery-stage img[src^="${thumb}"]`);
  const original = page.locator(`.gallery-stage img[src^="${full}"]`);
  await expect(preview).toBeVisible({ timeout: 12000 });
  await expect(original).not.toBeVisible();
  await expect(page.locator('.stored-image-preview-label')).toHaveText('Миниатюра');
  expect(previewRequests).toBeGreaterThanOrEqual(2);
  expect(originalRequests).toBeGreaterThanOrEqual(1);
  recovered = true;
  await expect(original).toBeVisible({ timeout: 12000 });
  await expect(preview).toHaveCount(0);
  await expect(page.locator('.stored-image-preview-label')).toHaveCount(0);
  expect(externalImages).toBe(0);
});

test('source image waits for storage, retries locally and never requests origin', async ({ page }) => {
  const digest = 'a'.repeat(64);
  let requests = 0;
  let externalImages = 0;
  page.on('request', request => {
    if (request.resourceType() === 'image' && new URL(request.url()).hostname !== 'localhost') externalImages++;
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === `/api/source-images/${digest}`) {
      requests++;
      return requests === 1
        ? route.fulfill({ status: 503, headers: { 'Retry-After': '3' }, body: 'pending' })
        : route.fulfill({ contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64') });
    }
    if (path === '/api/places/1') return route.fulfill({ json: {
      id: 1, name: 'Тест хранилища', latitude: 55.3, longitude: 37.7, region: 'Москва',
      description: '', category_id: 1, condition: 'unknown', access: 'unknown', status: 'published',
    } });
    if (path === '/api/places/1/source-photos') return route.fulfill({ json: {
      items: [{ image_url: `/api/source-images/${digest}`, source_url: 'https://yandex.ru/maps/org/test/123/', title: 'Фото', original_image_url: 'https://avatars.mds.yandex.net/original.jpg' }], total: 1,
    } });
    if (path === '/api/auth/me') return route.fulfill({ json: { user: null, csrf: null } });
    if (path === '/api/categories') return route.fulfill({ json: { items: [], total: 0 } });
    if (path === '/api/map') return route.fulfill({ json: { type: 'FeatureCollection', features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto('/?place=1');
  const image = page.locator(`img[src^="/api/source-images/${digest}"]`).first();
  await expect(page.getByText('Загрузка фотографии…').first()).toBeVisible();
  await expect(image).toBeVisible({ timeout: 12000 });
  expect(await image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(1);
  expect(requests).toBeGreaterThanOrEqual(2);
  expect(externalImages).toBe(0);
});

test('source gallery recovers from a temporary failure after the API cooldown', async ({ page }) => {
  let requests = 0;
  await page.clock.install();
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/places/1') return route.fulfill({ json: {
      id: 1, name: 'Лагерь Слава', latitude: 55.8, longitude: 37.0,
      description: '', category_id: 1, status: 'published',
    } });
    if (path === '/api/places/1/source-photos') {
      requests++;
      return requests === 1
        ? route.fulfill({ status: 502, json: { detail: 'Источник недоступен' } })
        : route.fulfill({ json: { items: [{ image_url: '/api/source-images/' + 'a'.repeat(64),
            source_url: 'https://vk.com/album-97053640_272512036', title: 'Фото' }], total: 1 } });
    }
    if (path === '/api/auth/me') return route.fulfill({ json: { user: null, csrf: null } });
    if (path === '/api/map') return route.fulfill({ json: { type: 'FeatureCollection', features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto('/?place=1');
  await expect(page.getByText('Фото источника временно недоступны', { exact: true }).first()).toBeVisible();
  await page.clock.fastForward(29_000);
  expect(requests).toBe(1);
  await page.clock.fastForward(2_000);
  await expect(page.locator('.gallery-total')).toHaveText('1 фото');
  expect(requests).toBe(2);
});
