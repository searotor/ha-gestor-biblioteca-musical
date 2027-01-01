// What only happens in the browser. Run by test_screen.py: node screen.js <address>
const { chromium } = require('playwright');
const assert = require('assert');
const HEADERS = { 'X-Remote-User-Id': 'u-screen', 'X-Remote-User-Name': 'Ada', 'X-Remote-User-Groups': 'system-admin' };
const PHONE = { width: 390, height: 740 }, DESK = { width: 1200, height: 700 };
const listAt = page => page.evaluate(() => document.getElementById('albums').scrollTop);
const shows = (page, n) => page.waitForFunction(n => document.querySelectorAll('#results .album').length >= n, n);
const near = (page, y) => page.waitForFunction(y => Math.abs(document.getElementById('albums').scrollTop - y) < 5, y);
const someAlbum = page => page.evaluate(async () => (await (await fetch('api/albums')).json()).albums[0].id);
const status = (page, more) => page.route('**/api/status', async r => {
  try { const real = await r.fetch(); await r.fulfill({ json: { ...await real.json(), ...more } }); } catch { /* the page has gone meanwhile */ }
});
const menu = async (page, text) => { await page.click('#where'); await page.click(`#menu >> text=${text}`); };

// On a telephone, who comes back to the list is where they were, also after the menu has taken them to the beginning.
async function position(page, url) {
  await page.goto(url);
  await page.waitForSelector('#results .album');
  await page.click('#results .more');
  await shows(page, 70);
  for (const begin of [false, true]) {
    if (begin) { await menu(page, 'Biblioteca'); await page.waitForTimeout(300); assert.strictEqual(await listAt(page), 0); }
    const album = page.locator('#results .album').nth(begin ? 40 : 65);
    await album.scrollIntoViewIfNeeded();
    const before = await listAt(page);
    assert(before > 100);
    await album.click();
    await page.waitForSelector('.songs');
    assert(!await page.isVisible('#albums') && !await page.isVisible('#top'));
    await page.click('.back a');
    await near(page, before);
    await shows(page, begin ? 41 : 66);
  }
}
position.size = PHONE;

// With room, the list stays beside the album: where it was, marked, and it can be looked for something else.
async function beside(page, url) {
  await page.goto(url);
  await page.waitForSelector('#results .album');
  const album = page.locator('#results .album').nth(30);
  await album.scrollIntoViewIfNeeded();
  const before = await listAt(page), title = await album.locator('strong').textContent();
  await album.click();
  await page.waitForSelector('.songs');
  assert.strictEqual(await listAt(page), before);
  assert.strictEqual(await page.textContent('#results [aria-current] strong'), title);
  await page.click('.tabs >> text=Datos');
  await page.waitForSelector('.fields');
  assert.strictEqual(await listAt(page), before);
  await page.fill('#search', 'nada se llama así');
  await page.waitForSelector('text=No se ha encontrado nada.');
  assert.strictEqual(await page.textContent('main h1'), title);
  await page.fill('#search', '');
  await shows(page, 60);
  await page.click('.tabs >> text=Canciones');
  await page.click('#artists a >> nth=1');
  await page.waitForFunction(() => location.hash.includes('artista='));
  await page.waitForFunction(() => document.querySelectorAll('#results .album').length < 60);
  await page.goBack();
  await page.waitForSelector('.songs');
}
beside.size = DESK;

// Each field says what there was, and leaving with something to save asks first.
async function editing(page, url) {
  await page.goto(url);
  const ident = await someAlbum(page), year = '.field:has-text("Año") input';
  await page.goto(`${url}#editar?album=${ident}`);
  await page.waitForSelector(year);
  const was = await page.inputValue(year);
  assert(await page.isDisabled('text=Revisar y guardar'));
  await page.fill(year, '1901');
  await page.waitForSelector(`text=Antes: ${was || 'vacío'}`);
  await page.waitForSelector('text=1 dato cambiado, sin guardar');
  await page.click('.tabs >> text=Letras');
  await page.waitForSelector(year, { state: 'hidden' });
  assert(await page.isVisible('textarea')); // an album of a single song too
  let asked = 0;
  page.on('dialog', d => { asked++; return d.dismiss(); });
  await page.click('.tabs >> text=Canciones');
  await page.waitForTimeout(300);
  assert.strictEqual(asked, 1);
  await page.click('.tabs >> text=Datos');
  assert.strictEqual(await page.inputValue(year), '1901');
  await page.fill(year, was);
  await page.waitForSelector('text=Sin cambios');
}
editing.size = DESK;

// What there was can be put back in the list of genres.
async function genres(page, url) {
  await page.goto(url);
  await page.goto(`${url}#editar?album=${await someAlbum(page)}`);
  await page.waitForSelector('button.select');
  const before = await page.textContent('button.select');
  await page.click('button.select');
  await page.click('.panel .check >> nth=1');
  assert.notStrictEqual(await page.textContent('button.select'), before);
  await page.click('text=Dejar como estaba');
  assert.strictEqual(await page.textContent('button.select'), before);
}
genres.size = PHONE;

// What Music Assistant does with the genres is told where the genres are, and only if there is something to say.
async function elsewhere(page, url) {
  let said = { off: ['Casa <b>'], twins: [['Clásica', 'Clásica'], ['Electrónica', 'Música electrónica']] };
  await page.route('**/api/status', async r => { try { const real = await r.fetch(); await r.fulfill({ json: { ...await real.json(), ma_genres: said } }); } catch { /* gone */ } });
  await page.goto(`${url}#generos`);
  const text = await page.textContent('.card:has-text("no quedan igual")');
  for (const part of ['(Casa <b>)', 'Propagar los géneros de las canciones', '«Clásica», que allí sale dos veces', '«Electrónica» y «Música electrónica»', 'Fusionar géneros']) assert(text.includes(part), part);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  said = { off: [], twins: [] };
  await page.reload();
  await page.waitForSelector('text=Son los que tienen las canciones');
  assert.strictEqual(await page.locator('text=no quedan igual').count(), 0);
}
elsewhere.size = PHONE;

// An album that may be there already: nothing is chosen beforehand, and nothing can be done until a person does.
async function doubt(page, url) {
  const id = 'a'.repeat(32), track = { stored: 'x', name: 'x.flac', title: 'Tema', track: 1, format: 'FLAC', length: 1, year: 2018 };
  const release = n => ({ release: `r${n}`, artist: 'Grupo', album: 'Disco', year: 2018, country: '', label: '', media: 'CD', discs: 1, track_count: 1, similarity: 0.9, differences: [], missing: [], extra: [] });
  const item = { id, version: 3, state: 'waiting', reason: 'duplicate', title: 'Grupo - Disco', user_name: 'Ada', created: 1, updated: Date.now() / 1000, tracks: [track], films: [], candidates: [release(1), release(2)], chosen: {},
    duplicates: [{ albumartist: 'Grupo', album: 'Disco', year: 1998, path: 'Grupo/Disco', folders: 1, tracks: 10, format: ['MP3'], bitrate: 320000 }] };
  const sent = [];
  await page.route('**/api/imports', r => r.fulfill({ json: [item] }));
  await page.route(`**/api/imports/${id}`, r => r.fulfill({ json: item }));
  await page.route('**/decide', r => { sent.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
  page.on('dialog', d => d.accept());
  const open = async () => { await page.goto('about:blank'); await page.goto(`${url}#importacion/${id}`); await page.waitForSelector('fieldset'); await page.waitForSelector('.actions >> text=Elige una opción'); };
  const go = '.actions button.main', pick = text => page.click(`label.choice:has-text("${text}")`);
  await open();
  assert.strictEqual(await page.locator('fieldset input:checked').count(), 0);
  assert(await page.isDisabled(go));
  await pick('Conservar los dos');
  assert(await page.isDisabled(go)); // and which edition it is
  await page.click('label.choice:has-text("2018") >> nth=1');
  await page.click(go);
  await open();
  await pick('Completarlo');
  assert(!await page.isVisible('input[name=release]'));
  await page.setViewportSize(PHONE);
  await page.click('.actions >> text=Más opciones');
  await page.click('dialog >> text=Importar con sus etiquetas');
  await page.waitForSelector('text=Has marcado «Completarlo»');
  await page.setViewportSize(DESK);
  await page.click('.actions >> text=Completar el álbum');
  await open();
  await pick('Sustituirlo');
  await page.click('label.choice:has-text("2018") >> nth=0');
  await page.click(go);
  await page.waitForTimeout(200);
  assert.deepStrictEqual(sent, [{ version: 3, action: 'candidate', release: 'r2', keep_both: true }, { version: 3, action: 'complete', path: 'Grupo/Disco', skip: false },
    { version: 3, action: 'candidate', release: 'r1', replace: 'Grupo/Disco' }]);
  await status(page, { level: 'user' });
  await open();
  assert.strictEqual(await page.locator('text=Sustituirlo').count(), 0);
}
doubt.size = DESK;

// Who only looks finds nothing to change with. The server does not let them either.
async function looking(page, url) {
  await status(page, { level: 'viewer', waiting: 2 });
  await page.goto(url);
  await page.click('#results .album');
  await page.waitForSelector('.songs');
  assert.strictEqual(await page.locator('.tabs, .songs .box, main >> text=Editar').count(), 0);
  await page.click('.back a');
  await page.click('#where');
  assert.deepStrictEqual((await page.locator('#menu > :is(a, button):visible').allTextContents()).map(t => t.trim().split(/\s/)[0]), ['Biblioteca', 'Importaciones', 'Géneros', 'Historial', 'Acerca']);
  await page.keyboard.press('Escape');
  assert(!await page.isVisible('#menu') && !await page.isVisible('#add'));
  await menu(page, 'Importaciones');
  await page.waitForSelector('#queue > *');
  assert.strictEqual(await page.locator('.drop').count(), 0);
}
looking.size = PHONE;

// Nothing goes out of the screen, in any section.
async function fits(page, url) {
  await page.goto(url);
  const ident = await someAlbum(page);
  await works(page, { now: Array.from({ length: 120 }, (_, n) => change(n % 9, { ref: `cambio/${n}` })) }); // the ring takes its room
  await status(page, { waiting: 12 });
  for (const at of ['biblioteca', `album/${ident}`, `editar?album=${ident}`, 'importaciones', 'generos', 'carpetas', 'copias', 'historial', 'espacio', 'configuracion', 'acerca'])
    for (const width of [340, 390, 859, 860, 1179, 1180]) {
      await page.setViewportSize({ width, height: 700 });
      if (width === 340) { await page.goto(`${url}#${at}`); await page.waitForTimeout(250); }
      const out = await page.evaluate(() => [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect(); if (e.closest('#activity svg')) return false; return r.width && !e.closest('.scroll, .hide') && (r.right > innerWidth + 1 || r.left < -1); }).map(e => `${e.tagName}.${e.className}`));
      assert.deepStrictEqual(out, [], `${at} a ${width}`);
    }
}
fits.size = PHONE;

// The ring says how many changes there are left, from any screen, and opens the queue.
const change = (n, more) => ({ ref: `cambio/${String(n).repeat(32)}`, kind: 'edit', state: 'queued', title: `Disco ${n}`, user_name: 'Ada', at: Date.now() / 1000, message: null, reason: null, begun: false, blocked: false, held: false, done: null, total: null, unit: null, current: null, ...more });
const LONG = change(1, { ref: `generos/${'a'.repeat(32)}`, kind: 'genre', title: 'Classical → Clásica', begun: true, done: 4, total: 13, unit: 'album', current: 'Un disco' });
const works = async (page, answer) => { const now = { now: [], recent: [], failed: [], last: 1, ...answer }; await page.route('**/api/queue', r => r.fulfill({ json: now }).catch(() => {})); return now; };
const ended = (id, action, more) => ({ id, at: Date.now() / 1000, user_name: 'Ada', action, title: 'Disco 2', detail: null, reason: null, outcome: 'done', mine: true, ref: null, ...more });

async function queue(page, url) {
  await status(page, { worker: true });
  const now = await works(page, {}), ring = page.locator('#activity');
  const says = text => page.waitForFunction(text => { const r = document.getElementById('activity'); return r && !r.hidden && r.textContent === text; }, text);
  await page.goto(url);
  await page.waitForSelector('#results .album');
  assert(!await ring.isVisible());
  const ident = await someAlbum(page);
  now.now = [LONG];
  await page.evaluate(() => poll());
  await says('1');
  const left = () => page.evaluate(() => Math.round(parseFloat(document.querySelector('#activity .part').style.strokeDashoffset)));
  assert.strictEqual(await left(), 69);
  assert.match(await ring.getAttribute('aria-label'), /1 cambio por terminar. Ahora, 4 de 13 álbumes/);
  // On every screen and size there is one, in sight.
  for (const at of ['biblioteca', `album/${ident}`, `editar?album=${ident}`, 'importaciones', 'generos', 'carpetas', 'papelera', 'copias', 'historial', 'espacio', 'configuracion', 'acerca'])
    for (const width of [390, 1200]) {
      await page.setViewportSize({ width, height: 700 });
      await page.goto(`${url}#${at}`);
      await page.waitForTimeout(200);
      const box = await ring.boundingBox();
      assert(box && box.y >= 0 && box.y < 60 && box.x + box.width <= width && box.x > width / 2, `${at} a ${width}: ${JSON.stringify(box)}`);
      assert.strictEqual(await page.evaluate(() => { const b = document.getElementById('activity').getBoundingClientRect(); return document.elementFromPoint(b.x + 22, b.y + 22).closest('button')?.id; }), 'activity', `${at} a ${width}`);
    }
  // Another one is asked, and it goes first: the long one keeps its place.
  now.now = [change(2), LONG, change(3, { kind: 'copy', ref: 'copias', title: 'Copia completa' })];
  await says('3');
  assert(await ring.evaluate(r => r.classList.contains('spin')));
  await ring.click();
  const heads = () => page.locator('.jobs h2').allTextContents(), rows = () => page.locator('.jobs .job strong').allTextContents();
  assert.deepStrictEqual(await heads(), ['En marcha', 'Después']);
  assert.deepStrictEqual(await rows(), ['Disco 2', 'Classical → Clásica', 'Copia completa']);
  assert.match(await page.textContent('.jobs'), /4 de 13 álbumes.*A continuación: Un disco/);
  now.now = [LONG]; now.recent = [ended(2, 'edited')]; now.last = 2;
  await page.waitForSelector('.jobs >> text=Terminado hace poco');
  assert.deepStrictEqual(await rows(), ['Classical → Clásica', 'Disco 2']);
  await page.keyboard.press('Escape');
  await page.waitForSelector('.jobs', { state: 'detached' });
  assert.strictEqual(await page.evaluate(() => document.activeElement.id), 'activity');
  // Stopped: it is seen until it goes on.
  now.now = [{ ...LONG, blocked: true, reason: 'library_down' }];
  await says('!');
  await ring.click();
  await page.waitForSelector('.jobs >> text=La biblioteca no está disponible');
  assert.deepStrictEqual(await heads(), ['Parado', 'Terminado hace poco']);
  await page.click('.jobs [aria-label=Cerrar]');
  now.now = [LONG];
  await says('1');
  // It is not there any more, but nobody says that it was done: no green mark.
  const quiet = async more => { Object.assign(now, { now: [], ...more }); await page.evaluate(() => poll()); await page.waitForSelector('#activity', { state: 'hidden' }); now.now = [LONG]; await page.evaluate(() => poll()); await says('1'); };
  await quiet({});
  await quiet({ last: 3, recent: [ended(3, 'genre_failed', { outcome: 'cancelled' })] });
  // A step of the long one, while the row is being pressed: the row is still there and it opens.
  await ring.click();
  await page.waitForSelector('.jobs .job');
  await page.locator('.jobs .job').first().hover();
  await page.mouse.down();
  now.now = [{ ...LONG, done: 5 }];
  await page.evaluate(() => poll());
  await page.mouse.up();
  await page.waitForFunction(() => location.hash.startsWith('#generos/'));
  await page.waitForSelector('.jobs', { state: 'detached' });
  // And who goes with the keyboard does not lose the place.
  await ring.click();
  await page.waitForSelector('.jobs .job');
  await page.locator('.jobs .job').first().focus();
  now.now = [{ ...LONG, done: 6 }];
  await page.waitForSelector('.jobs >> text=6 de 13 álbumes');
  assert(await page.evaluate(() => document.activeElement.matches('.job')));
  await page.keyboard.press('Escape');
  await page.waitForSelector('.jobs', { state: 'detached' });
  // The end is said for a moment, and then there is nothing.
  now.now = []; now.last = 5; now.recent = [ended(5, 'genre_changed')];
  await page.waitForSelector('#activity.done');
  assert.strictEqual(await page.textContent('#said'), 'Cambios terminados');
  await page.waitForSelector('#activity', { state: 'hidden', timeout: 6000 });
  assert(await page.evaluate(() => document.activeElement !== document.body));
  // What was not done stays until it has been read.
  now.last = 6; now.failed = [ended(6, 'edit_failed', { outcome: 'failed',  ref: `cambio/${'d'.repeat(32)}` })];
  await page.evaluate(() => poll());
  await says('!');
  await page.reload();
  await says('!');
  await ring.click();
  await page.waitForSelector('.jobs >> text=No se ha podido');
  await page.click('.jobs .job');
  await page.waitForFunction(() => location.hash.startsWith('#cambio/dd'));
  await page.waitForSelector('.jobs', { state: 'detached' });
  await page.waitForSelector('#activity', { state: 'hidden' });
}
queue.size = PHONE;

// What could not be done is read or accepted for all the devices of this person: the server keeps it.
async function accepting(page, url) {
  await status(page, { worker: true });
  const wrong = n => ended(n, 'edit_failed', { outcome: 'failed', key: `h${n}`, title: `Disco ${n}`, ref: `cambio/${'d'.repeat(32)}` }), said = [];
  const now = await works(page, { seen: 0, failed: [wrong(9), wrong(8), wrong(7)] });
  await page.route('**/api/queue/*', r => {
    const body = r.request().postDataJSON(); said.push([r.request().url().split('/').pop(), body]);
    if (body.at) now.seen = body.at; else now.failed = now.failed.filter(f => !body.keys.includes(f.key));
    return r.fulfill({ json: {} });
  });
  await page.goto(url);
  const at = now.failed[0].at, titles = () => page.locator('.jobs .job strong').allTextContents();
  await page.waitForSelector('#activity.bad');
  await page.click('#activity');
  await page.waitForSelector('.jobs >> text=No se ha podido');
  assert.deepStrictEqual(said, [['seen', { at: Math.max(...now.failed.map(f => f.at)) }]]);
  await page.locator('.jobs button:text-is("Entendido")').nth(1).click();
  await page.waitForFunction(() => document.querySelectorAll('.jobs .job').length === 2);
  assert.deepStrictEqual(await titles(), ['Disco 9', 'Disco 7']);
  assert.deepStrictEqual(said.at(-1), ['accept', { keys: ['h8'] }]);
  await page.click('.jobs >> text=Quitar todos los avisos');
  await page.waitForFunction(() => !document.querySelector('.jobs .job'));
  assert.deepStrictEqual(said.at(-1), ['accept', { keys: ['h9', 'h7'] }]);
  assert.deepStrictEqual(await titles(), []);
  await page.click('.jobs [aria-label=Cerrar]');
  // Seen in another device: it is in the queue, and nothing calls for attention.
  now.failed = [wrong(9)]; now.seen = at + 100;
  await page.reload();
  await page.waitForSelector('#results .album');
  await page.waitForTimeout(500);
  assert(!await page.isVisible('#activity'));
}
accepting.size = PHONE;

// By when they came, and the last one in the bar, in every width.
async function arrived(page, url) {
  await works(page, {});
  let last = { id: await (await page.goto(url), someAlbum(page)), album: 'Un título bastante largo que no cabe entero en la barra', albumartist: 'Ada', at: 1 };
  await page.route('**/api/status', async r => { try { const real = await r.fetch(); await r.fulfill({ json: { ...await real.json(), worker: true, latest: last } }); } catch { /* gone */ } });
  await page.goto(`${url}#biblioteca?orden=nuevos`);
  await page.reload();
  await page.waitForSelector('#results .album');
  assert.strictEqual(await page.locator('#results h2').first().textContent(), 'Hoy');
  assert.match(await page.locator('#order [aria-pressed=true]').textContent(), /Añadido ↓/);
  await page.click('#order >> text=Añadido');
  await page.waitForFunction(() => location.hash.includes('orden=primeros'));
  for (const width of [320, 360, 375, 386, 387, 390, 412, 700, 900, 1200]) {
    await page.setViewportSize({ width, height: 700 });
    await page.waitForTimeout(80);
    const seen = await page.evaluate(() => {
      const inside = n => [...document.querySelectorAll(n)].filter(e => e.offsetParent).map(e => e.getBoundingClientRect());
      const bar = inside('#top > *'), order = document.getElementById('order'), last = order.lastElementChild.getBoundingClientRect(), at = document.querySelector('#latest .art').getBoundingClientRect();
      return { wide: document.documentElement.scrollWidth, out: bar.some(b => b.right > innerWidth + 0.5 || b.left < 0), over: bar.some((a, n) => bar.some((b, m) => m > n && a.right > b.left + 1 && b.right > a.left + 1)), order: last.right - order.getBoundingClientRect().right, art: [at.width, at.height],
        cut: [...order.children].some(b => b.scrollWidth > b.clientWidth + 1), title: document.getElementById('section').getBoundingClientRect().right > document.getElementById('where').getBoundingClientRect().right };
    });
    assert(seen.wide <= width && !seen.out && !seen.over && seen.order <= 0 && !seen.cut && !seen.title && seen.art[0] === 40 && seen.art[1] === 40, `${width}: ${JSON.stringify(seen)}`);
  }
  await page.setViewportSize(PHONE);
  assert.match(await page.getAttribute('#latest', 'aria-label'), /^Último añadido: Un título/);
  await page.click('#latest');
  await page.waitForSelector('.songs');
  last = null;
  await page.goto(`${url}#biblioteca`);
  await page.evaluate(() => poll());
  assert(!await page.isVisible('#latest'));
}
arrived.size = PHONE;

// Saving shows it at once, without waiting for the next look.
async function atOnce(page, url) {
  await status(page, { worker: true });
  await page.goto(url);
  const ident = await someAlbum(page);
  await page.goto(`${url}#editar?album=${ident}`);
  await page.fill('.field:has-text("Año") input', '1907');
  await page.click('text=Revisar y guardar');
  const from = Date.now();
  await page.click('dialog button.main');
  await page.waitForSelector('#activity');
  assert(Date.now() - from < 2000);
  assert.strictEqual((await page.textContent('#activity')).trim(), '1');
}
atOnce.size = DESK;

// What is slow, or left half done in one screen, does not change another.
async function leaving(page, url) {
  await page.goto(url);
  const [one, two] = await page.evaluate(async () => (await (await fetch('api/albums')).json()).albums.slice(0, 2).map(a => a.id));
  await page.click('#find');
  await page.goto(`${url}#carpetas`);
  await page.waitForSelector('text=Carpetas de la biblioteca');
  assert(await page.isVisible('#where') && await page.isVisible('#add'));
  await page.setViewportSize(DESK);
  await page.goto(`${url}#biblioteca`);
  await page.waitForSelector('#results .album');
  await page.fill('#search', 'grupo');
  await page.click('#add');
  await page.waitForTimeout(500);
  assert.strictEqual(new URL(page.url()).hash, '#importaciones');
  await page.route(`**/editable?album=${one}`, async r => { await new Promise(done => setTimeout(done, 700)); await r.continue().catch(() => {}); });
  await page.goto(`${url}#editar?album=${one}`);
  await page.waitForTimeout(100);
  await page.goto(`${url}#editar?album=${two}`);
  const year = '.field:has-text("Año") input';
  await page.waitForSelector(year);
  await page.fill(year, '1901');
  await page.waitForTimeout(1000);
  let asked = 0;
  page.on('dialog', d => { asked++; return d.dismiss(); });
  await page.click('.tabs >> text=Canciones');
  await page.waitForTimeout(200);
  assert.strictEqual(asked, 1);
  await page.fill(year, '1902');
  await page.waitForSelector('text=1 dato cambiado, sin guardar');
}
leaving.size = PHONE;

// The link can be copied by hand even if the browser does not let the button do it. Music Assistant is invented.
async function share(page, url) {
  const link = 'https://www.music-assistant.io/app/play?uri=library%3A%2F%2Falbum%2F6&player=local';
  await status(page, { ma_on: true });
  await page.route(/\/share\?mark=[0-9a-f]{16}$/, r => r.request().url().includes('/songs/') ? r.fulfill({ status: 409, json: { error: 'No se puede saber' } }) : r.fulfill({ json: { url: link } }));
  await page.addInitScript(() => { Object.defineProperty(navigator, 'clipboard', { value: undefined }); document.execCommand = () => false; });
  await page.goto(url);
  await page.goto(`${url}#album/${await someAlbum(page)}`);
  await page.click('.acts button:has-text("Compartir")');
  await page.waitForSelector('dialog input');
  assert.strictEqual(await page.inputValue('dialog input'), link);
  await page.click('dialog button:text-is("Copiar")');
  await page.waitForSelector('text=cópialo a mano');
  assert.strictEqual(await page.evaluate(() => { const i = document.querySelector('dialog input'); return i.value.slice(i.selectionStart, i.selectionEnd); }), link);
  await page.click('dialog button:text-is("Cerrar")');
  await page.click('.songs button[aria-label^="Más acciones"]');
  await page.click('dialog >> text=Compartir');
  await page.waitForSelector('dialog >> text=No se puede saber');
  assert.strictEqual(await page.locator('dialog input').count(), 0);
}
share.size = PHONE;

// A song that has to be looked at is not chosen by itself. The files and what is found in them are invented.
async function mending(page, url) {
  const id = 'a'.repeat(32), one = { path: 'Grupo/Disco/04 Tema.m4a', cause: 'structure', kind: 'mp4', size: 9000, version: '9000-1', album: 1, title: 'Tema', saving: false };
  const other = { ...one, path: 'Grupo/Disco/05 Rota.m4a', cause: 'cut', version: '9000-2' }, empty = { ...one, path: 'Grupo/Disco/06 Vacía.m4a', cause: 'empty', kind: null, version: '0-1' };
  const found = { state: 'ready', identical: false, same: true, length: 60, old_length: 60, missing: 0, rough: false, differs: false, taken: false, to_convert: false, no_cover: false, filled: [], size: 9000 };
  let sent;
  await status(page, { problems: 3 });
  await page.route('**/api/problems', r => r.fulfill({ json: { files: [one, other, empty], checking: false } }));
  await page.route('**/api/repairs', r => { sent = r.request().postDataJSON(); return r.fulfill({ json: { id } }); });
  await page.route(`**/api/repairs/${id}`, r => r.fulfill({ json: { swap: false, user_name: 'Ada', working: false, files: [{ ...found, ...one, id: 'b'.repeat(32), name: '04 Tema.m4a' },
    { ...found, ...other, id: 'c'.repeat(32), name: '05 Rota.m4a', missing: 12, filled: ['title', 'album'] }, { ...empty, id: 'd'.repeat(32), state: 'hopeless', reason: 'empty' }] } }));
  await page.route(`**/api/repairs/${id}/accept`, r => { sent = r.request().postDataJSON(); return r.fulfill({ json: { edits: [] } }); });
  await page.goto(url);
  await page.click('text=Ver qué les pasa');
  await page.waitForSelector('text=Está cortado');
  assert.strictEqual(await page.locator('li button:text-is("Analizar y reparar")').count(), 2); // an empty one cannot be mended
  await page.click('text=Elegir todos');
  await page.click('.actions >> text=Analizar y reparar 3 archivos');
  await page.waitForSelector('text=Faltan unos 12 segundos');
  assert.deepStrictEqual(sent.files.map(f => f.version), ['9000-1', '9000-2', '0-1']);
  assert(await page.isVisible('text=título, álbum'));
  assert.deepStrictEqual(await page.locator('li input[type=checkbox]').evaluateAll(all => all.map(b => b.checked)), [true, false]);
  await page.click('text=Usar la elegida');
  await page.waitForFunction(() => !document.querySelector('.actions .main')?.disabled);
  assert.deepStrictEqual(sent, { files: ['b'.repeat(32)], sure: [] });
  await page.click('text=La he revisado y quiero usarla');
  await page.click('text=Usar las 2 elegidas');
  await page.waitForTimeout(300);
  assert.deepStrictEqual(sent.sure, ['c'.repeat(32)]);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}
mending.size = PHONE;

// A song that cannot be read does not keep the others from being edited.
async function broken(page, url) {
  await status(page, { worker: true });
  await page.goto(url);
  const ident = await someAlbum(page), wrong = { id: 9999, path: 'Grupo/Disco/07 Rota.m4a', cause: 'other_kind', kind: 'mp3' };
  let none = false;
  await page.route(/api\/editable\?/, async r => { const got = await (await r.fetch()).json(); return r.fulfill({ json: { ...got, songs: none ? [] : got.songs, broken: [wrong] } }); });
  await page.goto(`${url}#editar?album=${ident}`);
  await page.waitForSelector('text=Por dentro es un MP3, aunque su nombre termina en .m4a.');
  await page.fill('.field:has-text("Año") input', '1901');
  await page.waitForSelector('text=1 dato cambiado, sin guardar');
  await page.fill('.field:has-text("Año") input', '');
  none = true;
  page.on('dialog', d => d.accept());
  await page.goto(`${url}#editar?canciones=9999`);
  await page.waitForSelector('h1:has-text("07 Rota.m4a")');
  assert(!await page.isVisible('text=Las demás se pueden editar'));
}
broken.size = DESK;

(async () => {
  const browser = await chromium.launch();
  for (const test of [position, beside, editing, genres, elsewhere, doubt, looking, fits, leaving, share, queue, accepting, arrived, mending, broken, atOnce].filter(t => !process.argv[3] || t.name === process.argv[3])) {
    const context = await browser.newContext({ extraHTTPHeaders: HEADERS, viewport: test.size }), page = await context.newPage();
    page.setDefaultTimeout(10000);
    page.on('pageerror', e => { throw e; });
    await test(page, process.argv[2]);
    await context.close();
    console.log(test.name);
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
