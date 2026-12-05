const { execFileSync } = require('node:child_process');
const { mkdirSync, readFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('../../../../web/node_modules/playwright');

async function verifyRegions(page) {
  const regions = await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(Array.from(document.images, (image) => image.decode()));
    const fonts = [...document.fonts].filter(({ family }) => family.includes('Public Sans'));
    if (fonts.length !== 2 || fonts.some(({ status }) => status !== 'loaded')) {
      throw new Error('Expected both chart and poster font weights.');
    }
    const mm = (px) => Math.round(px * 25.4 / 96 * 10) / 10;
    return Array.from(document.querySelectorAll('[data-region]'), (region) => {
      const area = region.getBoundingClientRect();
      const items = Array.from(region.matches('p') ? [region] : region.querySelectorAll('h1, h2, h3, p, img'), (node) => {
        if (node.tagName === 'IMG') return node.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(node);
        return range.getBoundingClientRect();
      });
      return {
        region: region.dataset.region,
        width: mm(area.width),
        height: mm(area.height),
        bottom: mm(area.bottom - Math.max(...items.map((item) => item.bottom))),
        right: mm(area.right - Math.max(...items.map((item) => item.right))),
      };
    });
  });
  console.table(regions);
  if (regions.some(({ bottom, right }) => bottom < -0.3 || right < -0.3)) {
    throw new Error('Section III content exceeds its print region.');
  }
}

async function verifyFigureText(browser) {
  const page = await browser.newPage();
  try {
    for (const file of ['autonomous-benchmark-authoring.svg', 'recursive-self-improvement.svg', 'integrated-future-state.svg',
      'qualification-funnel.svg', 'rsi-trajectory.svg']) {
      await page.goto(pathToFileURL(join(__dirname, '../../diagrams/methodology/editorial-automation', file)).href);
      const overflow = await page.evaluate(async () => {
        await document.fonts.ready;
        const { width, height } = document.documentElement.viewBox.baseVal;
        return [...document.querySelectorAll('text')].filter((label) => {
          const rect = label.getBBox();
          return rect.x < -1 || rect.y < -1 || rect.x + rect.width > width + 1 ||
            rect.y + rect.height > height + 1;
        }).map((label) => label.textContent);
      });
      if (overflow.length) throw new Error('Figure label overflow in ' + file + ': ' + overflow.join(', '));
    }
  } finally {
    await page.close();
  }
}

async function render() {
  const { page_mm: [width, height] } = JSON.parse(readFileSync(join(__dirname, 'content.json'), 'utf8'));
  const directory = resolve(process.argv[2] || join(__dirname, 'previews'));
  mkdirSync(directory, { recursive: true });
  const prefix = join(directory, 'section-iii-automate');
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
    });
    await page.goto(pathToFileURL(join(__dirname, 'section.html')).href);
    await page.emulateMedia({ media: 'print' });
    await verifyRegions(page);
    await verifyFigureText(browser);
    await page.pdf({ path: prefix + '.pdf', preferCSSPageSize: true, printBackground: true });
    const info = execFileSync('pdfinfo', [prefix + '.pdf'], { encoding: 'utf8' });
    const size = info.match(/^Page size:\s+([\d.]+) x ([\d.]+) pts/m);
    if (!/^Pages:\s+1$/m.test(info) || !size || Math.abs(Number(size[1]) * 25.4 / 72 - width) > 0.5
        || Math.abs(Number(size[2]) * 25.4 / 72 - height) > 0.5) {
      throw new Error('Expected one page matching the declared print size.\n' + info);
    }
    execFileSync('pdftoppm', ['-singlefile', '-r', '180', '-png', prefix + '.pdf', prefix]);
    console.log('Verified a single ' + width + ' × ' + height + ' mm print page and 180 dpi PNG.');
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
