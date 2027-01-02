import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';
import { catalog } from '../tools/host/shell/portable/catalog.mjs';
import { loadPlayer } from '../tools/host/player/preview.mjs';

// XOS_PLAYWRIGHT=/path/to/playwright/index.mjs node --test tests/player_browser.mjs
const playwright = process.env.XOS_PLAYWRIGHT;
const origin = 'http://localhost';
const node = (...args) => execFileSync(process.execPath, args, { cwd: join(import.meta.dirname, '..') });

function build(dir, title, rgb) {
  const path = join(dir, title + '.bin');
  writeFileSync(join(dir, 'player.json'), JSON.stringify({
    bundle:'test.xapp', width:1280, height:720, title
  }));
  writeFileSync(join(dir, 'test.xang'), `# Test
# @memory 16384
store 28 ${rgb}
store 27 1
store 8192 1
copy 25 8193 1
store 8194 20
store 8195 30
store 8196 40
store 8197 255
store 8200 12345
ok
`);
  node('tools/host/player/build.mjs', dir, path);
  const buffer = readFileSync(path);
  assert.equal(buffer.toString('ascii', 0, 4), 'XAZ4');
  return { path, title, buffer, rgb, hash:createHash('sha256').update(buffer).digest('hex') };
}

async function running(view, app, embedded = false) {
  const canvas = view.locator('#display');
  await canvas.waitFor();
  assert.equal(await view.locator('#heading').textContent(), app.title);
  assert.equal(await view.locator('#hash').getAttribute('title'), app.hash);
  assert.equal(await view.locator('#picker').isVisible(), false);
  assert.equal(await view.locator('#another').isVisible(), !embedded);
  assert.equal(await view.locator('#home').isVisible(), embedded);
  assert.equal(await canvas.evaluate(c => {
    const [r,g,b] = c.getContext('2d').getImageData(0,0,1,1).data;
    return (r << 16) | (g << 8) | b;
  }), app.rgb);
}

test('Chromium Web Player', { skip: !playwright && 'set XOS_PLAYWRIGHT' }, async t => {
  const { chromium } = await import(playwright);
  const dir = mkdtempSync(join(realpathSync(tmpdir()), 'xos-browser-'));
  t.after(() => rmSync(dir, { recursive:true, force:true }));
  mkdirSync(join(dir, 'assets/art'), { recursive:true });
  writeFileSync(join(dir, 'assets/art/index.json'), '{}');
  writeFileSync(join(dir, 'assets/ja.json'), '{}');
  writeFileSync(join(dir, 'test.xapp'), '{"version":1,"entry":"test.xang"}');
  const red = build(dir, 'Red', 0xff0000);
  const blue = build(dir, 'Blue', 0x0000ff);
  const green = build(dir, 'Green', 0x00ff00);
  const html = join(dir, 'player.html');
  node('tools/host/player/preview.mjs', '--player', html);
  const browser = await chromium.launch();
  t.after(() => browser.close());
  t.diagnostic(browser.version());

  async function open(t, pages, denyStorage = false) {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    t.after(async () => {
      await page.close();
      assert.deepEqual(errors, []);
    });
    page.setDefaultTimeout(8000);
    // Serve generated HTML on a stable origin without opening a listening port.
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      const body = url.origin === origin && pages[url.pathname];
      return body ? route.fulfill({ contentType:'text/html', body }) : route.abort();
    });
    if (denyStorage) await page.addInitScript(() => {
      Object.defineProperty(window, 'indexedDB', {
        get() { throw new DOMException('Denied', 'SecurityError'); }
      });
    });
    await page.goto(origin);
    return page;
  }

  const standalone = { '/':readFileSync(html) };
  const upload = (name, buffer) => ({ name, buffer, mimeType:'application/octet-stream' });
  await t.test('register, reload, select, return, update, reject corruption and delete', async t => {
    const page = await open(t, standalone);
    const button = name => page.getByRole('button', { name, exact:true });
    async function list(...names) {
      await page.locator('#picker:not([inert]) #add').waitFor();
      assert.deepEqual((await page.locator('#apps li button:first-child').allTextContents()).sort(), names);
    }
    async function install(name, buffer, success = true) {
      await page.locator('#install').setInputFiles(upload(name, buffer));
      const log = page.locator('#log');
      await log.waitFor();
      if (success) assert.equal(await log.textContent(), name.toLowerCase() + ' を保存しました。');
      else assert.match(await log.textContent(), /^操作できませんでした/);
    }
    const both = ['a.bin', 'b.bin'];
    await list();
    await install('A.bin', red.buffer);
    await install('b.bin', blue.buffer);
    await page.reload();
    for (const [name, app] of [['b.bin', blue], ['a.bin', red]]) {
      await list(...both);
      await button(name).click();
      await running(page, app);
      await page.locator('#another').click();
    }
    await list(...both);
    await install('a.bin', green.buffer);
    await list(...both);
    await install('A.bin', red.buffer.subarray(0, 24), false);
    await page.reload();
    await list(...both);
    await button('a.bin').click();
    await running(page, green);
    await page.locator('#another').click();
    await list(...both);
    page.once('dialog', dialog => dialog.accept());
    await button('b.bin を削除').click();
    await page.locator('#log').filter({ hasText:'削除しました' }).waitFor();
    await page.reload();
    await list('a.bin');
    await button('a.bin').click();
    await running(page, green);
  });

  await t.test('open once when IndexedDB access throws', async t => {
    const page = await open(t, standalone, true);
    await page.locator('#hint').filter({ hasText:'保存先を利用できません' }).waitFor();
    assert.equal(await page.locator('#add').isVisible(), false);
    await page.locator('#file').waitFor();
    await page.locator('#file').setInputFiles(upload('a.bin', red.buffer));
    await running(page, red);
    await page.locator('#assist').click();
    assert.equal(await page.locator('#go').isVisible(), false);
    await page.locator('#manual summary').click();
    await page.locator('#command').fill('tap 123 45');
    await page.locator('#apply').click();
    assert.equal(await page.locator('#log').textContent(), '一手実行しました');
    await page.locator('#another').click();
    await page.locator('#file').waitFor();
    assert.equal(await page.locator('#apps li').count(), 0);
  });

  await t.test('shell iframe boots directly and returns home', async t => {
    const page = await open(t, {
      '/':`<script>
        window.messages = [];
        addEventListener('message', event => {
          messages.push(event.data);
          if (event.data === 'xos-ready')
            event.source.postMessage({type:'xos-open', model:'none'}, location.origin);
        });
      </script><iframe src="/app"></iframe>`,
      '/app':(await loadPlayer(red.path)).html
    });
    await page.waitForFunction(() => window.messages.includes('xos-ready'));
    const frame = page.frameLocator('iframe');
    await running(frame, red, true);
    await frame.locator('#home').click();
    await page.waitForFunction(() => window.messages.includes('xos-home'));
    assert.deepEqual(await page.evaluate(() => window.messages), ['xos-ready', 'xos-home']);
  });

  await t.test('AI sees only active commands without handoff and stops on touch', async t => {
    const page = await open(t, {
      '/':`<script>
        addEventListener('message', event => {
          if (event.data === 'xos-ready')
            event.source.postMessage({type:'xos-open', model:'codex', token:'test'}, location.origin);
        });
      </script><iframe src="/app" width="900" height="650"></iframe>`,
      '/app':(await loadPlayer(red.path)).html
    });
    const frame = page.frameLocator('iframe');
    await running(frame, red, true);
    const turns = [];
    await page.route('**/turn', route => {
      turns.push(route.request().postDataJSON());
      if (turns.length === 1) return route.fulfill({json:{command:'tap 123 45'}});
      // Leave the next request pending until the user takes control.
    });
    await frame.locator('#assist').click();
    await frame.locator('#notice').filter({hasText:'アプリの画面と公開情報'}).waitFor();
    await frame.locator('#prompt').fill('進めて');
    if (process.env.XOS_SCREENSHOTS) await frame.locator('#agent').screenshot({path:join(process.env.XOS_SCREENSHOTS, 'agent.png')});
    assert.equal(turns.length, 0);
    const second = page.waitForRequest(req => req.url() === origin + '/turn' && turns.length === 1);
    await frame.locator('#go').click();
    const request = await second;
    assert.equal(request.method(), 'POST');
    const failed = page.waitForEvent('requestfailed', req => req === request);
    await frame.locator('#display').click();
    await failed;
    assert.equal(await frame.locator('#go').isEnabled(), true);
    assert.deepEqual(turns, [0,123].map(x => ({
      token:'test', prompt:'進めて\n', state:'Recent inputs ' + (x ? 'tap 123 45' : ''),
      scene:[1,red.rgb,1,x,20,30,40,255,0,0]
    })));
  });

  await t.test('pick and switch real shell apps on desktop and phone', async t => {
    const { MachineRoom, serve, options, viewer } = await prepare(dir, { quiet:true });
    const player = catalog(dir, loadPlayer);
    const room = new MachineRoom({ ...options, player, ai:false });
    const server = await serve({ host:'127.0.0.1', port:0, viewer, player, frame:room.frame.bind(room),
      appPage:room.appPage.bind(room), play:room.play.bind(room) });
    t.after(async () => { server.close(); await room.close(); });
    for (const [width,height] of [[1280,720],[390,844]]) {
      const page = await browser.newPage({viewport:{width,height}});
      const errors = [];
      page.on('pageerror', err => errors.push(err.message));
      t.after(() => page.close());
      page.setDefaultTimeout(10000);
      await page.goto('http://127.0.0.1:' + server.address().port + '/?model=none');
      const menu = page.locator('#openPlayer');
      const frame = page.frameLocator('iframe');
      for (const app of [blue, red]) {
        await menu.click();
        const item = page.getByRole('button', {name:app.title, exact:true});
        await item.waitFor();
        if (process.env.XOS_SCREENSHOTS) await page.screenshot({path:join(process.env.XOS_SCREENSHOTS, width + '.png')});
        if (app === blue) await page.keyboard.press('Enter');
        else await item.click();
        await frame.locator('#heading').filter({ hasText:app.title }).waitFor();
        await running(frame, app, true);
        await frame.locator('#home').click();
        await page.locator('#foreground').waitFor({state:'hidden'});
      }
      for (let i = 0; i < 18; i++) writeFileSync(join(dir, 'test' + i + '.bin'), green.buffer);
      await menu.click();
      await page.getByRole('button', {name:'次のページ'}).click();
      await page.getByRole('button', {name:'前のページ'}).waitFor();
      assert.equal(await page.locator('#appList button:not([data-page])').count(), 1);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#appList').isVisible(), false);
      assert.equal(await menu.evaluate(el => document.activeElement === el), true);
      for (let i = 0; i < 18; i++) rmSync(join(dir, 'test' + i + '.bin'));
      assert.deepEqual(errors, []);
    }
  });
});
