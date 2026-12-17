// Starts a private test server and leaves the user's database untouched.
import { chromium } from 'playwright-core'
import { randomUUID } from 'node:crypto'
import { spawn } from 'node:child_process'
import { mkdir, mkdtemp } from 'node:fs/promises'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'
import { setTimeout as wait } from 'node:timers/promises'
const origin = 'http://127.0.0.1:8079'
const python =
  process.env.DESK_PYTHON ||
  (process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
await mkdir('tmp', { recursive: true })
const data = await mkdtemp(resolve('tmp', 'flows-'))
const server = spawn(
  python,
  ['-m', 'uvicorn', 'desk.api:app', '--no-access-log', '--port', '8079', '--host', '127.0.0.1'],
  {
    env: { ...process.env, DESK_DATA: data, DESK_SECURE_COOKIE: '0' },
    stdio: 'inherit',
    windowsHide: true,
  },
)
const errors = []
let browser
try {
  for (let i = 0; i < 40; i++) {
    if (server.exitCode != null) throw Error('Could not start isolated test server.')
    await wait(350)
    if (
      await fetch(origin + '/api/health')
        .then((r) => r.ok)
        .catch(() => false)
    )
      break
  }
  if (server.exitCode != null) throw Error('Test server unavailable.')
  browser = await chromium.launch({ channel: 'chrome' })
  const page = await browser.newPage()
  const other = await browser.newPage()
  for (const p of [page, other]) p.on('pageerror', (e) => errors.push(e.message))
  async function click(p, name) {
    await p.getByRole('button', { name, exact: true }).first().click()
  }
  async function signup(p, name, email) {
    await p.locator('[name=name]').fill(name)
    await p.locator('[name=email]').fill(email)
    await p.locator('[name=password]').fill(randomUUID())
  }
  await page.goto(origin)
  await click(page, 'Create a practice')
  await signup(page, 'Mary Cruz', 'mary@accounting.example')
  await page.locator('[name=practice]').fill('Harbor')
  await click(page, 'Create practice')
  await click(page, 'Add client')
  await page.locator('dialog input').fill('Maple')
  await click(page, 'Create workspace')
  await page.getByRole('heading', { name: 'Maple' }).waitFor()
  await click(page, 'Practice team')
  await click(page, 'Invite member')
  await page.locator('dialog input[type=email]').fill('peter@customer.example')
  await page.locator('dialog select').selectOption('client')
  await page.locator('dialog input[type=radio]').check()
  await click(page, 'Create invitation')
  const url = await page.locator('dialog input[readonly]').inputValue()
  assert.ok(url.startsWith(origin + '/#join='))
  await other.goto(url)
  await signup(other, 'Peter Park', 'peter@customer.example')
  await click(other, 'Join practice')
  await other.getByRole('heading', { name: 'Maple' }).waitFor()
  assert.equal(await other.getByText('Practice team').count(), 0)
  await click(page, 'Done')
  await click(page, 'Close')
  const group =
    process.env.DESK_FIXTURES || 'UBI_SDE_Dense_Demo_Fixtures_Candidate/UBI_SDE_Dense_Demo_Fixtures'
  const folder = resolve(group, '04_OCR_And_Recovery')
  await other
    .locator('[type=file]')
    .setInputFiles([
      resolve(folder, '01_text_invoice.pdf'),
      resolve(folder, 'corrupted_invoice_expected_failure.pdf'),
    ])
  await other.locator('.docrow.ready').waitFor()
  await other.locator('.docrow.failed').waitFor()
  await other.locator('[type=file]').setInputFiles(resolve(folder, '01_text_invoice.pdf'))
  await other.getByText('1 already uploaded').waitFor()
  assert.equal(await other.locator('.docrow.ready').count(), 1)
  await page.reload()
  await click(page, '01_text_invoice.pdf')
  await page.getByText('11890.00', { exact: true }).waitFor()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByText('Export JSON').click(),
  ])
  assert.ok(download.suggestedFilename().endsWith('.json'))
  await click(page, 'Close')
  await click(page, 'Retry')
  await page.getByText(/Attempt 2\/3/).waitFor()
  assert.deepEqual(errors, [])
  console.log(
    'PASS: self-service signup, client invite, batch upload, ready/failed, duplicate, export and retry',
  )
} finally {
  await browser?.close()
  server.kill()
}
