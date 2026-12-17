// The seeded credentials stay on loopback. Browser contexts have independent cookie jars.
import { chromium } from 'playwright-core'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
const origin = 'http://127.0.0.1:8173'
const credentials = (await readFile('data/demo-logins.txt', 'utf8'))
  .trim()
  .split(/\r?\n/)
  .map((s) => s.split(/\s{3}/))
const browser = await chromium.launch({ channel: 'chrome' })
async function login(entry) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 820 } })
  page.setDefaultTimeout(12000)
  await page.goto(origin)
  await page.locator('input[name=email]').fill(entry[2])
  await page.locator('input[name=password]').fill(entry[3])
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.locator('.practice').waitFor()
  return page
}
async function workspace(page, client) {
  await page.locator('nav').getByText(client, { exact: false }).click()
  await page.getByRole('heading', { name: client, exact: true }).waitFor()
  await page.locator('.docrow.ready').first().waitFor()
  await page.getByRole('button', { name: 'Ask Desk' }).click()
  await page.getByLabel('Question', { exact: true }).waitFor()
  await page.locator('.loading').waitFor({ state: 'hidden' })
}
async function ask(page, q) {
  const input = page.getByLabel('Question', { exact: true })
  await input.fill(q)
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/chat') && r.request().method() === 'POST'),
    input.press('Enter'),
  ])
  assert.ok(res.ok())
  const answer = await res.json()
  await page.locator('.loading').waitFor({ state: 'hidden' })
  return answer
}
try {
  const [owner, staff, pine] = await Promise.all([
    login(credentials[0]),
    login(credentials[1]),
    login(credentials[3]),
  ])
  await workspace(owner, 'Juniper Transit')
  await workspace(staff, 'Meridian Venue Works')
  const steel = 'Who supplied our steel?'
  const [juniper, meridian] = await Promise.all([ask(owner, steel), ask(staff, steel)])
  assert.match(juniper.answer, /Northforge/)
  assert.match(meridian.answer, /Rivetlane/)
  assert.doesNotMatch(meridian.answer, /Northforge/)
  const repeated = await ask(staff, steel)
  assert.equal(repeated.cache, 'hit')
  const roles =
    'Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer? Cite the supplier’s bill and the manufacturer’s registration separately.'
  const all = await ask(staff, roles)
  assert.match(all.answer, /05DEMOX0105A1ZX/)
  const invoice = all.citations.find((s) => s.name.includes('distributor'))
  await staff.getByLabel('Search scope').selectOption(invoice.document_id)
  const one = await ask(staff, roles)
  assert.doesNotMatch(one.answer, /05DEMOX0105A1ZX/)
  assert.match(one.answer, /not found/i)
  await workspace(owner, 'Cedar Fulfilment')
  assert.equal(await owner.getByText(/Northforge/).count(), 0)
  const cedar = await ask(
    owner,
    'What is the claim deadline for a delayed temperature-controlled shipment?',
  )
  assert.equal(cedar.citations[0].page, 13)
  await owner.locator('article').last().locator('.answer .ref').first().click()
  const href = await owner.getByLabel('Open source page').getAttribute('href')
  assert.ok(href.endsWith('/pages/13'))
  for (const [page, status] of [
    [owner, 200],
    [staff, 404],
    [pine, 404],
  ]) {
    const result = await page.request.get(new URL(href, origin).href)
    assert.equal(result.status(), status)
  }
  console.log(
    'PASS: separate firms and users, steel answers, repeated search, filter, history reset, same page URL 200/404/404',
  )
} finally {
  await browser.close()
}
