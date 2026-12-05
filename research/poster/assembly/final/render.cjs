const { mkdirSync, readFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('../../../../web/node_modules/playwright');

const pages = ['masthead', 'documentary-gains', 'build', 'methodology', 'results', 'section-ii-c', 'rsi', 'key-learnings'];

async function checkLayout(page, name) {
  const failures = await page.evaluate(async () => {
    await document.fonts.ready;
    const images = [...document.images];
    await Promise.all(images.map((image) => image.decode()));
    const canvas = document.body.getBoundingClientRect();
    const regions = [...document.querySelectorAll('[data-region]')];
    return regions.flatMap((region) => {
      const box = region.getBoundingClientRect();
      return [...region.querySelectorAll('h1, h2, h3, p, figcaption, strong')].flatMap((node) => {
        const range = document.createRange();
        range.selectNodeContents(node);
        const rect = range.getBoundingClientRect();
        const excess = Math.max(Math.max(canvas.top, box.top) - rect.top,
          rect.bottom - Math.min(canvas.bottom, box.bottom),
          canvas.left - rect.left, rect.right - canvas.right);
        if (excess <= 3) return [];
        return [region.dataset.region + ' / ' + node.textContent + ' (' + (excess * 25.4 / 96).toFixed(1) + ' mm)'];
      });
    });
  });
  if (failures.length) throw new Error(name + ' overflows: ' + failures.join('; '));
}

async function render() {
  if (!process.argv[2]) throw new Error('Pass the directory for rendered module proofs.');
  const directory = resolve(process.argv[2]);
  mkdirSync(directory, { recursive: true });
  const layout = JSON.parse(readFileSync(join(__dirname, 'layout.json'), 'utf8'));
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    for (const name of pages) {
      const module = layout.modules.find((item) => item.proof === name + '.pdf');
      const page = await browser.newPage({
        viewport: {
          width: Math.ceil(layout.content_width_mm / 25.4 * 96),
          height: Math.ceil(module.height_mm / 25.4 * 96),
        },
      });
      await page.goto(pathToFileURL(join(__dirname, name + '.html')).href);
      await page.emulateMedia({ media: 'print' });
      await checkLayout(page, name);
      await page.pdf({ path: join(directory, module.proof), preferCSSPageSize: true, printBackground: true });
      await page.close();
    }
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
