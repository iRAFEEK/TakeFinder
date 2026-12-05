const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');

(async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.BROWSER_BINARY || undefined});
  try {
    const page = await browser.newPage();
    const keys = ['a'.repeat(64), 'b'.repeat(64)];
    let imports = 0, requested;
    await page.route('**/index', async route => {
      assert.equal(route.request().headers()['x-takefinder'], 'local');
      await route.fulfill({json:{key:keys[imports++], speech:true}});
    });
    await page.route('**/search', async route => {
      requested = route.request().postDataJSON();
      const clip = requested.clips.at(-1);
      await route.fulfill({json:[{clip,start:4,end:5,visual:'red notebook',speech:'start again'}]});
    });
    await page.goto(process.argv[2]);
    const select = page.locator('select');
    assert.equal(await select.count(), 1, 'A clip selector must support all clips and an individual clip.');
    const buffer = fs.readFileSync('factory/scenarios/scene.mp4');
    await page.locator('input[type=file]').setInputFiles(['opening.mp4','second.mp4'].map(name=>({name,mimeType:'video/mp4',buffer})));
    await page.waitForFunction(()=>document.querySelector('select').options.length === 3);
    const field = page.locator('input[type=search],input[type=text],input:not([type])').first();
    await field.fill('red notebook');
    await Promise.all([page.waitForResponse(r=>r.url().endsWith('/search')), field.press('Enter')]);
    assert.deepEqual(new Set(requested.clips), new Set(keys));
    await select.selectOption({label:'second.mp4'});
    await Promise.all([page.waitForResponse(r=>r.url().endsWith('/search')), field.press('Enter')]);
    assert.deepEqual(requested.clips,[keys[1]]);
    assert.equal(requested.query,'red notebook');
    const hit = page.getByRole('button').filter({hasText:/0:04|00:04/}).last();
    await hit.click({timeout:4000});
    await page.waitForFunction(()=>{const v=document.querySelector('video');return v && v.currentTime>=3.9 && v.currentTime<7;},null,{timeout:5000});
    console.log('PASS import two clips, search whole library, select second clip, click result and seek to 4s.');
  } finally {await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
