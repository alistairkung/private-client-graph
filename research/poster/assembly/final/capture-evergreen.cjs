const { mkdirSync } = require('node:fs');
const { join } = require('node:path');
const { chromium } = require('../../../../web/node_modules/playwright');

const origin = 'https://127.0.0.1:4173';
const matter = 'ff985caf-60c5-4e65-a238-f3c26381c369';
const deviceScaleFactor = 6;

function crop(left, top, right, bottom) {
  const x = Math.floor(left);
  const y = Math.floor(top);
  return { x, y, width: Math.ceil(right) - x, height: Math.ceil(bottom) - y };
}

async function capture() {
  const output = join(__dirname, 'captures');
  mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage({
      ignoreHTTPSErrors: true,
      viewport: { width: 1512, height: 982 },
      deviceScaleFactor,
      reducedMotion: 'reduce',
    });
    await page.route('**/*', (route) => {
      const request = route.request();
      return new URL(request.url()).origin === origin && request.method() === 'GET' ?
        route.continue() : route.abort();
    });
    await page.goto(origin + '/app/matters/' + matter);
    await page.getByRole('heading', { name: 'Evergreen Family Trust', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Alice Chen — parent of — Bob Chen', exact: true }).click();
    const highlight = page.locator('.source-text mark').first();
    await highlight.waitFor();
    if (await highlight.textContent() !== 'Alice Chen confirmed that Alice Chen and David Chen are the parents of Bob Chen.') {
      throw new Error('The selected Source highlight differs from the approved synthetic example.');
    }
    await page.evaluate(() => document.fonts.ready);

    const graph = await page.locator('.graph-container').boundingBox();
    const details = page.locator('.react-flow__node, .edge-label, .graph-tools');
    const items = await details.evaluateAll((nodes) => nodes.map((node) => {
      const rect = node.getBoundingClientRect();
      return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
    }));
    const graphClip = crop(
      Math.max(graph.x, Math.min(...items.map((rect) => rect.left)) - 7),
      Math.max(graph.y, Math.min(...items.map((rect) => rect.top)) - 14),
      Math.min(graph.x + graph.width, Math.max(...items.map((rect) => rect.right)) + 7),
      Math.min(graph.y + graph.height, Math.max(...items.map((rect) => rect.bottom)) + 8),
    );
    const text = await page.locator('.source-text').boundingBox();
    const mark = await highlight.boundingBox();
    const evidenceClip = crop(text.x - 4, mark.y - 25, text.x + text.width + 4, mark.y + mark.height + 6);

    for (const [name, clip] of [['graph', graphClip], ['evidence', evidenceClip]]) {
      await page.screenshot({ path: join(output, 'evergreen-' + name + '.png'), clip });
      console.log(name, clip.width * deviceScaleFactor, '×', clip.height * deviceScaleFactor, 'px');
    }
  } finally {
    await browser.close();
  }
}

capture().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
