const { join, resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('../../../web/node_modules/playwright');

async function render() {
  const destination = process.argv[2];
  if (!destination) throw new Error('Pass the destination masthead.pdf path.');
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage();
    await page.goto(pathToFileURL(join(__dirname, 'masthead.html')).href);
    await page.emulateMedia({ media: 'print' });
    await page.evaluate(async () => {
      await document.fonts.ready;
      const body = document.body.getBoundingClientRect();
      for (const node of document.querySelectorAll('h1, p')) {
        const range = document.createRange();
        range.selectNodeContents(node);
        const rect = range.getBoundingClientRect();
        if (rect.top < body.top || rect.bottom > body.bottom || rect.right > body.right) {
          throw new Error('Masthead text exceeds its print region: ' + node.textContent);
        }
      }
    });
    await page.pdf({ path: resolve(destination), preferCSSPageSize: true, printBackground: true });
  } finally {
    await browser.close();
  }
}

render().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
