const { chromium } = require('../../../web/node_modules/playwright');
const { execFileSync } = require('node:child_process');
const { mkdirSync, readFileSync, writeFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');

async function render() {
  const { page: [width, height], concepts } = JSON.parse(readFileSync(join(__dirname, 'layouts.json'), 'utf8'));
  const output = resolve(process.argv[2] || __dirname);
  mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const paper = await browser.newPage({
    viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
  });

  try {
    for (const name of Object.keys(concepts)) {
      await paper.goto(pathToFileURL(join(__dirname, `${name}.html`)).href);
      await paper.emulateMedia({ media: 'print' });
      const measurements = await paper.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all(Array.from(document.images, (image) => image.decode()));
        const faces = Array.from(document.fonts).filter((font) => font.family.includes('Public Sans'));
        if (faces.length !== 2 || faces.some((font) => font.status !== 'loaded')) {
          throw new Error('Both self-hosted Public Sans weights must load before printing.');
        }
        const mm = (px) => Math.round(px * 25.4 / 96 * 10) / 10;
        return Array.from(document.querySelectorAll('[data-region]'), (region) => {
          const box = region.getBoundingClientRect();
          const children = Array.from(region.querySelectorAll('h1, h2, h3, p, figure, dt, dd, img, span, table'));
          const edge = Math.max(...children.map((child) => child.getBoundingClientRect().bottom));
          return {
            name: region.dataset.region,
            width: mm(box.width),
            height: mm(box.height),
            remaining: mm(box.bottom - edge),
            imageWidths: children.filter((child) => child.tagName === 'IMG').map((image) => {
              const rect = image.getBoundingClientRect();
              return mm(Math.min(rect.width, rect.height * image.naturalWidth / image.naturalHeight));
            }),
          };
        });
      });
      const overflow = measurements.filter((region) => region.remaining < -0.5);
      if (overflow.length) throw new Error(`${name} has overflowing regions: ${JSON.stringify(overflow)}`);
      const prefix = join(output, name);
      await paper.pdf({ path: `${prefix}.pdf`, preferCSSPageSize: true, printBackground: true });
      const info = execFileSync('pdfinfo', [`${prefix}.pdf`], { encoding: 'utf8' });
      if (!/^Pages:\s+1$/m.test(info)) throw new Error(`Expected one A0 page for ${name}:\n${info}`);
      const size = info.match(/^Page size:\s+([\d.]+) x ([\d.]+) pts/m);
      if (!size || Math.abs(Number(size[1]) * 25.4 / 72 - width) > 0.5
          || Math.abs(Number(size[2]) * 25.4 / 72 - height) > 0.5) {
        throw new Error(`Unexpected printed page size for ${name}:\n${info}`);
      }
      execFileSync('pdftoppm', ['-singlefile', '-r', '150', '-png', `${prefix}.pdf`, prefix]);
      writeFileSync(`${prefix}-measurements.json`, JSON.stringify(measurements, null, 2));
      console.log(`${name}: ${size[1]} × ${size[2]} pt`);
      console.log('All poster regions fit their assigned boxes.');
    }
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
