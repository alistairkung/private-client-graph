const { chromium } = require('../../../../web/node_modules/playwright');
const { execFileSync } = require('node:child_process');
const { mkdirSync, readFileSync, writeFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');

async function render() {
  const content = JSON.parse(readFileSync(join(__dirname, 'content.json'), 'utf8'));
  const [width, height] = content.page_mm;
  const output = resolve(process.argv[2] || join(__dirname, 'previews'));
  mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
    });
    await page.goto(pathToFileURL(join(__dirname, 'section.html')).href);
    await page.emulateMedia({ media: 'print' });
    const measurements = await page.evaluate(async ([sourceWidth, sourceHeight]) => {
      await document.fonts.ready;
      await Promise.all(Array.from(document.images, (image) => image.decode()));
      const fontFaces = Array.from(document.fonts).filter((font) => font.family.includes('Public Sans'));
      if (fontFaces.length !== 2 || fontFaces.some((font) => font.status !== 'loaded')) {
        throw new Error('Both Public Sans weights must load before rendering.');
      }
      for (const image of document.querySelectorAll('.capture-pane img')) {
        if (image.naturalWidth !== sourceWidth || image.naturalHeight !== sourceHeight) {
          throw new Error('The registered crop source dimensions differ.');
        }
      }

      const mm = (px) => Math.round(px * 25.4 / 96 * 10) / 10;
      return Array.from(document.querySelectorAll('[data-region]'), (region) => {
        const box = region.getBoundingClientRect();
        const geometry = 'h1, h2, p, strong, figcaption, .capture-pane, .architecture img';
        const children = Array.from(region.querySelectorAll(geometry), (node) => node.getBoundingClientRect());
        return {
          region: region.dataset.region,
          width: mm(box.width),
          height: mm(box.height),
          remaining: mm(box.bottom - Math.max(...children.map((child) => child.bottom))),
          rightClearance: mm(box.right - Math.max(...children.map((child) => child.right))),
        };
      });
    }, content.screenshot.source_px);
    console.table(measurements);
    const overflow = measurements.filter((region) => region.remaining < -0.4 || region.rightClearance < -0.4);
    if (overflow.length) throw new Error(`Section I overflow: ${JSON.stringify(overflow)}`);

    const prefix = join(output, 'section-i-build');
    await page.pdf({ path: `${prefix}.pdf`, preferCSSPageSize: true, printBackground: true });
    const info = execFileSync('pdfinfo', [`${prefix}.pdf`], { encoding: 'utf8' });
    const size = info.match(/^Page size:\s+([\d.]+) x ([\d.]+) pts/m);
    if (!/^Pages:\s+1$/m.test(info) || !size || Math.abs(Number(size[1]) * 25.4 / 72 - width) > 0.5
        || Math.abs(Number(size[2]) * 25.4 / 72 - height) > 0.5) {
      throw new Error(`Expected one ${width} × ${height} mm page:\n${info}`);
    }
    execFileSync('pdftoppm', ['-singlefile', '-r', '180', '-png', `${prefix}.pdf`, prefix]);
    writeFileSync(`${prefix}-measurements.json`, JSON.stringify(measurements, null, 2));
    console.log(`${width} × ${height} mm print section verified.`);
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
