const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.BROWSER_BINARY||undefined});
 try{
  const page=await browser.newPage();
  const routes=[];page.on('request',r=>routes.push(new URL(r.url()).pathname));
  let calls=0;
  await page.route('**/folder-index',route=>++calls===2?route.abort('failed'):route.continue());
  await page.goto(process.argv[2]);
  assert.equal(await page.locator('video').isVisible(),false,'Hide the empty player');
  const style=await page.locator('body').evaluate(el=>({color:getComputedStyle(el).backgroundColor,font:getComputedStyle(el).fontFamily}));
  assert(!['rgba(0, 0, 0, 0)','rgb(255, 255, 255)'].includes(style.color),'Library theme did not load');
  assert(!style.font.includes('Times New Roman'),'Library used the browser default font');
  await page.getByRole('button',{name:'Choose folder',exact:true}).click();
  const location=page.locator('#location');
  await page.waitForFunction(()=>!document.querySelector('#useFolder').disabled);
  while((await location.innerText())!=='/'){
   await page.getByRole('button',{name:'Up one folder'}).click();
   await page.waitForFunction(()=>!document.querySelector('#useFolder').disabled);
  }
  let path='';
  for(const part of process.argv[3].split('/').filter(Boolean)){
   path+='/'+part;
   await page.locator('#directories').getByRole('button',{name:part,exact:true}).click();
   await page.waitForFunction(wanted=>document.querySelector('#location').textContent===wanted,path);
  }
  await page.getByRole('button',{name:'Use this folder'}).click();
  await page.getByRole('button',{name:'Resume indexing'}).waitFor();
  assert.equal(calls,2);
  await page.getByText(/1 searchable · Connection interrupted/).waitFor();
  await page.getByRole('button',{name:'Resume indexing'}).click();
  await page.getByText(/2 searchable files/).waitFor();
  await page.getByLabel('Describe a moment').fill('second');
  await page.getByLabel('Describe a moment').press('Enter');
  await page.getByRole('button',{name:/0:04.*Takes\/second.mp4/}).click();
  await page.waitForFunction(()=>document.querySelector('video').currentTime>=3.9,null,{timeout:8000});
  assert(!routes.includes('/index'),'Folder mode must not POST file bytes');
  console.log('PASS nested folder discovery, file exclusion, search, direct original playback at 4s');
  for(const width of [375,1100]){
   await page.setViewportSize({width,height:800});
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Horizontal overflow');
   assert((await page.locator('#choose').boundingBox()).height>=44,'Choose folder touch target must be at least 44px tall');
   console.log('PASS responsive layout',width);
  }
  const original = await page.locator('video').getAttribute('src');
  await page.reload();
  await page.getByText(/2 searchable files/).waitFor();
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/folders/disconnect')),page.getByRole('button',{name:'Disconnect folder'}).click()]);
  const revoked=await page.request.get(new URL(original,process.argv[2]).href);
  assert.equal(revoked.status(),404);
  console.log('PASS reload and disconnect');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1});
