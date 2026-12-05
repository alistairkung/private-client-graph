const { execFileSync } = require('node:child_process');
const { mkdirSync, readFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('../../../../web/node_modules/playwright');

async function verifyPrintLayout(page) {
  const evidence = await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(Array.from(document.images, (image) => image.decode()));
    const faces = [...document.fonts].filter((face) => face.family.includes('Public Sans'));
    if (faces.length !== 2 || faces.some((face) => face.status !== 'loaded')) {
      throw new Error('Expected both Public Sans weights.');
    }
    const mm = (px) => Math.round(px * 25.4 / 96 * 10) / 10;
    const regions = Array.from(document.querySelectorAll('[data-region]'), (region) => {
      const frame = region.getBoundingClientRect();
      const items = Array.from(region.querySelectorAll('h1, h2, p, img, figcaption'), (node) => {
        const range = document.createRange();
        range.selectNode(node);
        return range.getBoundingClientRect();
      });
      return {
        region: region.dataset.region,
        width: mm(frame.width),
        height: mm(frame.height),
        remaining: mm(frame.bottom - Math.max(...items.map((item) => item.bottom))),
        right: mm(frame.right - Math.max(...items.map((item) => item.right))),
      };
    });
    return { regions, assets: Array.from(document.images, (image) => image.currentSrc) };
  });
  console.table(evidence.regions);
  if (evidence.regions.some(({ remaining, right }) => remaining < -0.3 || right < -0.3)) {
    throw new Error('Section II.A content exceeds its print region.');
  }
  return evidence.assets;
}

async function verifyArtwork(browser, assets) {
  const page = await browser.newPage();
  try {
    for (const asset of assets) {
      await page.goto(asset);
      const overflow = await page.evaluate(async () => {
        await document.fonts.ready;
        const view = document.documentElement.viewBox.baseVal;
        return Array.from(document.querySelectorAll('text')).filter((label) => {
          const box = label.getBBox();
          return box.x < view.x - 1 || box.y < view.y - 1 ||
            box.x + box.width > view.x + view.width + 1 || box.y + box.height > view.y + view.height + 1;
        }).map((label) => label.textContent);
      });
      if (overflow.length) throw new Error(`SVG text outside viewBox in ${asset}: ${overflow.join(', ')}`);
    }
  } finally {
    await page.close();
  }
}

async function render() {
  const { page_mm: [width, height] } = JSON.parse(readFileSync(join(__dirname, 'content.json'), 'utf8'));
  const directory = resolve(process.argv[2] || join(__dirname, 'previews'));
  mkdirSync(directory, { recursive: true });
  const prefix = join(directory, 'section-ii-a-evaluation-methodology');
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
    });
    await page.goto(pathToFileURL(join(__dirname, 'section.html')).href);
    await page.emulateMedia({ media: 'print' });
    await verifyArtwork(browser, await verifyPrintLayout(page));
    await page.pdf({ path: `${prefix}.pdf`, preferCSSPageSize: true, printBackground: true });
    const info = execFileSync('pdfinfo', [`${prefix}.pdf`], { encoding: 'utf8' });
    const size = info.match(/^Page size:\s+([\d.]+) x ([\d.]+) pts/m);
    if (!/^Pages:\s+1$/m.test(info) || !size || Math.abs(Number(size[1]) * 25.4 / 72 - width) > 0.5
        || Math.abs(Number(size[2]) * 25.4 / 72 - height) > 0.5) {
      throw new Error(`Expected one ${width} × ${height} mm page.\n${info}`);
    }
    execFileSync('pdftoppm', ['-singlefile', '-r', '180', '-png', `${prefix}.pdf`, prefix]);
    console.log(`Verified ${width} × ${height} mm; exported print PDF and 180 dpi PNG.`);
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
