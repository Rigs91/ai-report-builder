import path from "node:path";
import { pathToFileURL } from "node:url";

function readArg(name) {
  const index = process.argv.indexOf(name);
  if (index === -1 || index === process.argv.length - 1) {
    throw new Error(`Missing required argument: ${name}`);
  }
  return process.argv[index + 1];
}

const inputHtml = readArg("--input-html");
const outputPdf = readArg("--output-pdf");
const playwrightDir = readArg("--playwright-dir");
const playwrightModulePath = path.join(playwrightDir, "index.mjs");
const { chromium } = await import(pathToFileURL(playwrightModulePath).href);

const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage();
  await page.emulateMedia({ media: "print" });
  await page.goto(pathToFileURL(inputHtml).href, { waitUntil: "networkidle" });
  await page.pdf({
    path: outputPdf,
    format: "Letter",
    printBackground: true,
    margin: {
      top: "0.55in",
      right: "0.55in",
      bottom: "0.55in",
      left: "0.55in",
    },
  });
} finally {
  await browser.close();
}
