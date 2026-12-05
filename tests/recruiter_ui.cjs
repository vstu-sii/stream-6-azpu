const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.AZPU_CHROME_PATH, headless: true});
  const page = await browser.newPage({ viewport: { width: 1440, height: 980 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => dialog.accept());
  const base = process.env.AZPU_UI_URL || 'http://127.0.0.1:8000/';
  const api = '**/v1/ai/assessments';
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {
      value: {writeText: async () => { throw new Error('Clipboard unavailable'); }}
    });
  });
  await page.goto(base);
  assert.equal(await page.locator('#requirements input').count(), 1);
  await page.locator('#vacancy').fill('Пользовательская вакансия');
  await page.locator('#resume').fill('Я отвечал за выпуск сервиса.');
  await page.locator('#requirements input').first().fill('Выпуск сервиса');
  for (let i = 1; i < 8; i++) await page.locator('#add-requirement').click();
  assert.equal(await page.locator('#requirements input').count(), 8);
  assert.equal(await page.locator('#add-requirement').isDisabled(), true);
  await page.locator('#requirements button').last().click();
  assert.equal(await page.locator('#requirements input').count(), 7);

  for (let i = 0; i < 6; i++) await page.locator('#requirements button').last().click();
  await page.route(api, route => {
    const payload = route.request().postDataJSON();
    assert.equal(payload.resume_text, 'Я отвечал за выпуск сервиса.');
    assert.equal(payload.requirements.length, 1);
    assert.equal(payload.requirements[0].text, 'Выпуск сервиса');
    return route.fulfill({ json: { state: 'evidence_ready', findings: [
      { requirement_id: payload.requirements[0].id, status: 'needs_review', question: 'За какой этап выпуска вы отвечали?' }
    ] } });
  });
  await page.locator('#submit').click();
  await page.getByText('Выпуск сервиса', {exact:true}).waitFor();
  assert.equal(await page.locator('#findings textarea').inputValue(), 'За какой этап выпуска вы отвечали?');
  await page.unroute(api);

  async function load(example) {
    await page.locator('#example').selectOption(example);
    await page.locator('#load-example').click();
    assert.equal(await page.locator('#requirements input').count(), 3);
  }
  async function submit() {
    const next = page.waitForResponse(response => response.url().endsWith('/v1/ai/assessments'), { timeout: 65000 });
    await page.locator('#submit').click();
    const response = await next;
    await page.locator('#submit').waitFor({ state: 'visible' });
    return response;
  }

  await load('plans');
  let response = await submit();
  assert.equal(response.status(), 200);
  assert.equal((await response.json()).state, 'evidence_ready');
  await page.locator('#findings blockquote').waitFor();
  assert.equal(await page.locator('#findings .finding').count(), 3);
  assert.equal(await page.locator('#findings blockquote').count(), 1);
  assert.match(await page.locator('#findings blockquote').textContent(), /Python-скрипты/);
  await page.getByRole('button', { name: 'Найти в резюме' }).click();
  assert.match(await page.locator('#resume').evaluate(e => e.value.slice(e.selectionStart, e.selectionEnd)), /Python-скрипты/);

  await load('team');
  response = await submit();
  assert.equal(response.status(), 200);
  await page.getByText('Свидетельства не найдены.', { exact: false }).waitFor();
  assert.equal(await page.locator('#findings blockquote').count(), 0);
  const fastapi = page.locator('.finding').filter({ hasText: 'FastAPI' });
  assert.match(await fastapi.locator('textarea').inputValue(), /лично/);
  await fastapi.locator('textarea').fill('Какой API на FastAPI вы реализовали лично?');
  await fastapi.locator('input[type=checkbox]').check();
  await page.locator('#copy-questions').click();
  await page.locator('#copy-fallback').waitFor();
  assert.match(await page.locator('#copy-fallback').inputValue(), /Какой API на FastAPI/);
  assert.doesNotMatch(await page.locator('#copy-fallback').inputValue(), /PostgreSQL/);

  await page.route(api, route => route.fulfill({ status: 422, json: { code: 'invalid_input' } }));
  await submit();
  await page.getByText('Проверьте вакансию', { exact: false }).waitFor();
  assert.match(await page.locator('#resume').inputValue(), /коллеги/);
  await page.unroute(api);

  for (const [status, payload, expected] of [
    [200, {state:'manual_review',reason:'model_unavailable',findings:[]}, 'Модель недоступна'],
    [503, {code:'storage_unavailable'}, 'Сервис временно недоступен']
  ]) {
    await page.route(api, route => route.fulfill({status, json: payload}));
    await submit();
    await page.getByText(expected, {exact:false}).waitFor();
    assert.equal(await page.locator('#findings select').count(), 3);
    assert.match(await page.locator('#resume').inputValue(), /коллеги/);
    await page.locator('#findings select').first().selectOption('confirmed');
    await page.locator('#next-step').fill('Уточнить личный вклад на интервью');
    await page.locator('#copy-notes').click();
    await page.locator('#copy-fallback').waitFor();
    assert.match(await page.locator('#copy-fallback').inputValue(), /подтверждено вручную/);
    assert.match(await page.locator('#copy-fallback').inputValue(), /Уточнить личный вклад/);
    await page.unroute(api);
  }

  await page.route(api, route => route.abort());
  await page.locator('#submit').click();
  await page.getByText('Не удалось получить ответ от сервиса.', {exact:false}).waitFor();
  assert.match(await page.locator('#resume').inputValue(), /коллеги/);
  await page.unroute(api);
  await page.route(api, () => {});
  const pendingRequest = page.waitForRequest(request => request.url().endsWith('/v1/ai/assessments'));
  await page.locator('#submit').click();
  await pendingRequest;
  await page.locator('#manual').click();
  await page.getByText('Ручной разбор.', {exact: false}).waitFor();
  assert.equal(await page.locator('#findings select').count(), 3);
  assert.match(await page.locator('#resume').inputValue(), /коллеги/);
  await page.unroute(api);

  await page.setViewportSize({width: 390, height: 844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('PASS desktop/mobile; r03/r05 real API; 422, manual_review, 503 and network loss; 1–8 requirements, quote lookup and note export');
})().catch(error => { console.error(error); process.exit(1); });
