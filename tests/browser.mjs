// Runs against the local seeded demo only. Does not send credentials off-host.
import { chromium } from 'playwright-core'
import { readFile, mkdir } from 'node:fs/promises'
import assert from 'node:assert/strict'
const origin = 'http://127.0.0.1:8173'
const logins = await readFile('data/demo-logins.txt', 'utf8')
const [, , email, password] = logins.split('\n')[0].split(/\s{3}/)
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1366, height: 860 } })
page.setDefaultTimeout(12000)
const issues = []
page.on('pageerror', (e) => issues.push(e.message))
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const snap = async (name) => {
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: 'tmp/' + name + '.png' })
}
const ask = async (q) => {
  const input = page.getByLabel('Question', { exact: true })
  await input.fill(q)
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/chat') && r.request().method() === 'POST'),
    input.press('Enter'),
  ])
  await page.locator('.loading').waitFor({ state: 'hidden' })
}
try {
  await mkdir('tmp', { recursive: true })
  await page.goto(origin)
  await page.getByRole('heading', { name: 'Welcome back' }).waitFor()
  await snap('signin')
  await page.locator('input[name=email]').fill(email)
  await page.locator('input[name=password]').fill(password)
  await click('Sign in')
  await page.locator('nav').getByText('Juniper Transit').click()
  await page.getByText('01_steel_tax_invoice.pdf', { exact: true }).waitFor()
  await snap('workspace')
  await click('02_timber_handwritten_scan.pdf')
  await page.getByText('Cedarline Timber Company', { exact: true }).first().waitFor()
  await page.getByText('273877.48', { exact: true }).click()
  await page.locator('.highlight').waitFor()
  await page.waitForFunction(() => document.querySelector('.canvas img')?.naturalWidth > 100)
  await snap('extraction')
  await click('Close')
  await click('Ask Desk')
  await ask('Who supplied our steel?')
  assert.match(await page.locator('.answer').last().innerText(), /Northforge/)
  await page.locator('nav').getByText('Cedar Fulfilment').click()
  await click('Ask Desk')
  await ask('What is the claim deadline for a delayed temperature-controlled shipment?')
  assert.match(await page.locator('.answer').last().innerText(), /14 calendar days/)
  await snap('chat')
  await page.locator('article').last().locator('.answer .ref').first().click()
  await page.getByText('Page 13 of 24').waitFor()
  await page.waitForFunction(() => document.querySelector('.canvas img')?.naturalWidth > 100)
  await snap('citation')
  await click('Close')
  await click('Documents')
  await page.setViewportSize({ width: 390, height: 844 })
  await snap('mobile')
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390)
  await click('Open navigation')
  await click('Sign out')
  await page.getByRole('heading', { name: 'Welcome back' }).waitFor()
  assert.deepEqual(issues, [])
  console.log(
    'PASS: sign-in, client switch, extraction, chat, highlighted citation, mobile width, logout',
  )
} catch (e) {
  await snap('browser-error')
  console.error(issues)
  throw e
} finally {
  await browser.close()
}
