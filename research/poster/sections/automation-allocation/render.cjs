const { execFileSync } = require('node:child_process');
const { mkdirSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('../../../../web/node_modules/playwright');

const proofs = [['section-ii-c', 45], ['section-iii', 128]];
const width = 793;

async function checkLayout(page, name) {
  const overflow = await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all([...document.images].map((image) => image.decode()));
    const canvas = document.body.getBoundingClientRect();
    return [...document.querySelectorAll('[data-region]')].flatMap((region) => {
      const box = region.getBoundingClientRect();
      const boundary = {
        top: Math.max(canvas.top, box.top),
        left: Math.max(canvas.left, box.left),
        bottom: Math.min(canvas.bottom, box.bottom),
        right: Math.min(canvas.right, box.right),
      };
      return [...region.querySelectorAll('h1, h2, p, th, td, img')].filter((node) => {
        const range = document.createRange();
        range.selectNodeContents(node);
        const rect = node.tagName === 'IMG' ? node.getBoundingClientRect() : range.getBoundingClientRect();
        const tolerance = 2;
        return rect.top < boundary.top - tolerance || rect.left < boundary.left - tolerance ||
          rect.bottom > boundary.bottom + tolerance || rect.right > boundary.right + tolerance;
      }).map((node) => region.dataset.region + ' / ' + (node.textContent || node.tagName));
    });
  });
  if (overflow.length) throw new Error(name + ' content overflow: ' + overflow.join('; '));
}

async function render() {
  const directory = resolve(process.argv[2] || join(__dirname, 'previews'));
  mkdirSync(directory, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const figure = await browser.newPage();
    await figure.goto(pathToFileURL(join(__dirname, 'rsi-three-regions.svg')).href);
    const svgOverflow = await figure.evaluate(async () => {
      await document.fonts.ready;
      const { width, height } = document.documentElement.viewBox.baseVal;
      return [...document.querySelectorAll('text')].filter((label) => {
        const box = label.getBBox();
        return box.x < 0 || box.y < 0 || box.x + box.width > width ||
          box.y + box.height > height + .5;
      }).map((label) => label.textContent);
    });
    await figure.close();
    if (svgOverflow.length) throw new Error('RSI diagram label overflow: ' + svgOverflow.join('; '));
    for (const [name, height] of proofs) {
      const page = await browser.newPage({
        viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
      });
      await page.goto(pathToFileURL(join(__dirname, name + '.html')).href);
      await page.emulateMedia({ media: 'print' });
      await checkLayout(page, name);
      const prefix = join(directory, name);
      await page.pdf({ path: prefix + '.pdf', preferCSSPageSize: true, printBackground: true });
      const info = execFileSync('pdfinfo', [prefix + '.pdf'], { encoding: 'utf8' });
      const size = info.match(/^Page size:\s+([\d.]+) x ([\d.]+) pts/m);
      if (!/^Pages:\s+1$/m.test(info) || !size || Math.abs(Number(size[1]) * 25.4 / 72 - width) > .5 ||
          Math.abs(Number(size[2]) * 25.4 / 72 - height) > .5) {
        throw new Error('Incorrect physical page size for ' + name + ': ' + info);
      }
      execFileSync('pdftoppm', ['-singlefile', '-r', '180', '-png', prefix + '.pdf', prefix]);
      console.log(name + ' · ' + width + ' × ' + height + ' mm · 180 dpi');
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
