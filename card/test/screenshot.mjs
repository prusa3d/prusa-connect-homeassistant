// Screenshots of the card with the simulated Home Assistant. Run: node test/screenshot.mjs FOLDER name=query …
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

const root = path.resolve(import.meta.dirname, '../..'), types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript' };
const server = http.createServer((request, reply) => {
  const file = path.join(root, decodeURIComponent(new URL(request.url, 'http://x').pathname));
  fs.readFile(file, (error, data) => { reply.writeHead(error ? 404 : 200, { 'content-type': types[path.extname(file)] || 'application/octet-stream' }); reply.end(data); });
}).listen(0, '127.0.0.1');
const [folder, ...shots] = process.argv.slice(2);
const browser = await puppeteer.launch({ executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
for (const shot of shots) {
  const i = shot.indexOf('='), name = shot.slice(0, i), query = shot.slice(i + 1), page = await browser.newPage();
  page.on('pageerror', e => console.log(name, 'ERROR', e.message));
  page.on('console', m => m.type() !== 'log' && !/404/.test(m.text()) && console.log(name, m.text().slice(0, 200)));
  await page.setViewport({ width: Number(new URLSearchParams(query).get('width') || 700) + 24, height: 860 });
  await page.goto(`http://127.0.0.1:${server.address().port}/card/test/view.html?${query}`);
  await page.waitForFunction(() => window.card?._viewer?.model, { timeout: 60000 }).catch(e => console.log(name, e.message));
  await new Promise(r => setTimeout(r, 3500));
  console.log(name, await page.evaluate(() => JSON.stringify({ part: card._part, message: card._message, layer: card._viewer?.layerNo(), overflow: card.scrollWidth > card.clientWidth })));
  await (await page.$('#stage')).screenshot({ path: `${folder}/${name}.png` });
  await page.close();
}
await browser.close(); server.close();
