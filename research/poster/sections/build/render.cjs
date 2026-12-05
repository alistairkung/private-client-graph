const { chromium } = require('../../../../web/node_modules/playwright');
const { execFileSync } = require('node:child_process');
const { mkdirSync, readFileSync, writeFileSync } = require('node:fs');
const { basename, extname, join, resolve } = require('node:path');
const { fileURLToPath, pathToFileURL } = require('node:url');

async function renderDiagram(browser, source, output) {
  const page = await browser.newPage({
    viewport: { width: source.width, height: source.height },
    deviceScaleFactor: 2,
  });
  try {
    await page.goto(source.url);
    const fontsLoaded = await page.evaluate(async () => {
      await document.fonts.ready;
      const fonts = Array.from(document.fonts).filter((face) => face.family.includes('Public Sans'));
      return fonts.length === 2 && fonts.every((face) => face.status === 'loaded');
    });
    if (!fontsLoaded) throw new Error('Both embedded diagram font weights must load.');
    const filename = basename(fileURLToPath(source.url), '.svg');
    await page.locator('svg').first().screenshot({ path: join(output, `${filename}.png`), omitBackground: true });
  } finally {
    await page.close();
  }
}

async function render() {
  const content = JSON.parse(readFileSync(join(__dirname, 'content.json'), 'utf8'));
  const [width, height] = content.page_mm;
  const output = resolve(process.argv[2] || join(__dirname, 'previews'));
  const section = process.argv[3] || 'section.html';
  if (section !== basename(section) || extname(section) !== '.html') {
    throw new Error('Pass the HTML filename in the Section I directory as the second argument.');
  }
  const pilot = section !== 'section.html';
  mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: Math.ceil(width * 96 / 25.4), height: Math.ceil(height * 96 / 25.4) },
    });
    await page.goto(pathToFileURL(join(__dirname, section)).href);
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

    const prefix = join(output, pilot ? basename(section, '.html') : 'section-i-build');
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
    if (pilot) {
      const diagram = await page.locator('.architecture img').evaluate((image) => {
        const box = image.getBoundingClientRect();
        const artworkWidth = Math.min(box.width, box.height * image.naturalWidth / image.naturalHeight);
        return {
          url: image.currentSrc, width: image.naturalWidth, height: image.naturalHeight,
          printWidth: Math.round(artworkWidth * 25.4 / 96),
        };
      });
      console.log(`Architecture artwork width: ${diagram.printWidth} mm`);
      await renderDiagram(browser, diagram, output);
    }
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
