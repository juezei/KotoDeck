// npm run test:guide -- <已授权样本根目录>。CI 从 KOTODECK_REAL_SAMPLES 读取仓库外路径。
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { inflateSync } from 'node:zlib'
import { chromium, expect } from '@playwright/test'
import { build, preview } from 'vite'

const root = fileURLToPath(new URL('../../', import.meta.url))
const windows = process.platform === 'win32'
const sampleDir = process.argv[2] || process.env.KOTODECK_REAL_SAMPLES || (windows && 'D:/download/KotoDeck测试')
assert.ok(sampleDir, '请指定授权样本目录或设置 KOTODECK_REAL_SAMPLES')
const samples = resolve(sampleDir)
const python = process.env.KOTODECK_PYTHON || (windows ? 'python' : 'python3')
const channel = process.env.KOTODECK_BROWSER || (windows ? 'msedge' : 'chromium')
const renpy = 'renpy-butterfly-soup/ButterflySoup-2.20-pc'
const files = [
  renpy + '/ButterflySoup.exe', renpy + '/game/archive.rpa',
  'rpgvx-witchhouse/Game.exe', 'rpgvx-witchhouse/Game.ini', 'rpgvx-witchhouse/Game.rgss2a',
  'kirikiri-true-remembrance/game/true.exe',
  'godot-pong/godot-godotpong/Pong.exe', 'godot-pong/godot-godotpong/Pong.pck',
]
const hashes = () => files.map(file => createHash('sha256').update(readFileSync(join(samples, file))).digest('hex'))
const original = hashes()
const temp = mkdtempSync(join(tmpdir(), 'kd-d1-'))
const games = join(temp, 'games')
const projects = join(temp, 'data', 'projects')
const url = 'http://127.0.0.1:15175'
process.env.VITE_API_BASE = 'http://127.0.0.1:18775'
let api, vite, browser, page

// 只改本轮 Witch House 队列实际写出的标记，保留第二条有效决策以检测误清空。
async function verifyQueueRecovery() {
  const marksFile = 'quality_queue.json'
  const dirs = readdirSync(projects).filter(id => existsSync(join(projects, id, marksFile)))
  assert.equal(dirs.length, 1)
  const dir = join(projects, dirs[0])
  const saved = JSON.parse(readFileSync(join(dir, marksFile), 'utf8'))
  const [marks] = Object.values(saved.marks)
  const src = Object.keys(marks).find(key => marks[key].state === 'done')
  assert.ok(src)
  const valid = marks[src]
  const status = page.getByRole('combobox', { name: '处理状态' })

  async function refresh(filename) {
    const response = page.waitForResponse(res => res.url().endsWith('/quality-queue') && res.request().method() === 'POST')
    await page.getByRole('button', { name: '重置筛选' }).click()
    assert.equal((await response).status(), 200, filename)
    await expect(status).toBeEnabled()
    await expect(status).toContainText('已忽略 1')
    await expect(page.getByTestId('quality-queue-warning')).toContainText(filename)
  }

  for (const broken of [{ state: 'done' }, 'done', { ...valid, state: 'bogus' }]) {
    marks[src] = broken
    writeFileSync(join(dir, marksFile), JSON.stringify(saved))
    await refresh(marksFile)
    await expect(status).toContainText('已完成 0')
  }
  marks[src] = valid
  writeFileSync(join(dir, marksFile), JSON.stringify(saved))
  for (const filename of ['failed_items.json', 'qa_report.json', 'google_fallback.json']) {
    const path = join(dir, filename)
    const previous = existsSync(path) ? readFileSync(path) : null
    writeFileSync(path, '[]')
    await refresh(filename)
    await expect(status).toContainText('已完成 1')
    if (previous) writeFileSync(path, previous)
    else rmSync(path)
  }
  console.log('PASS: real queue recovered from 3 malformed decisions and 3 array-shaped files')
}

try {
  for (const file of files) {
    const dest = join(games, file)
    mkdirSync(dirname(dest), { recursive: true })
    copyFileSync(join(samples, file), dest)
  }
  api = spawn(python, ['run_server.py', '--port', '18775', '--data-dir', projects], {
    cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'],
  })
  await new Promise((resolve, reject) => {
    api.once('error', reject)
    api.once('exit', code => reject(new Error('API exit ' + code)))
    api.stdout.on('data', data => { if (data.toString().includes('127.0.0.1:18775')) resolve() })
  })
  const config = {
    root: join(root, 'desktop'), configLoader: 'runner', logLevel: 'error',
    build: { outDir: join(temp, 'dist') },
  }
  await build(config)
  vite = await preview({ ...config, preview: { host: '127.0.0.1', port: 15175, strictPort: true } })
  browser = await chromium.launch({ channel: channel === 'chromium' ? undefined : channel, headless: true })
  const errors = []
  async function open() {
    const p = await browser.newPage({ viewport: { width: 1366, height: 850 } })
    p.setDefaultTimeout(12000)
    p.on('pageerror', err => errors.push(err.message))
    await p.route(/\/api\/(library\/(translate-titles|auto-fill-covers)|update\/check)/, route => route.abort())
    await p.goto(url)
    return p
  }
  const started = Date.now()
  page = await open()
  const guide = page.getByRole('region', { name: '首次成功向导' })
  const button = (name, parent = page) => parent.getByRole('button', { name, exact: true })
  const click = (name, parent = guide) => button(name, parent).click()
  const check = (text) => expect(guide).toContainText(text, { timeout: 15000 })
  async function selectGame(query, label) {
    await page.getByPlaceholder(/搜索中文名/).fill(query)
    await check(label)
    await click('继续向导')
    await button('游戏库').first().waitFor()
    await expect(button('继续向导', guide)).toHaveCount(0)
    console.log(query, await guide.innerText())
  }
  const back = () => button('游戏库').last().click()
  await check('游戏库还是空的')
  await click('跳过向导')
  await page.reload()
  await expect(button('扫盘入库')).toBeEnabled({ timeout: 15000 })
  await expect(guide).toHaveCount(0)
  await button('更多操作').click()
  await button('首次成功向导').press('Enter')
  await click('去扫盘入库')
  await page.getByPlaceholder(/存放游戏/).fill(games)
  await button('开始扫描').click()
  await expect(page.getByText('离线提取（实验性）', { exact: true })).toBeVisible()
  await button('入库选中 (4)').click()
  await page.getByPlaceholder(/存放游戏/).waitFor({ state: 'hidden' })
  await selectGame('ButterflySoup', '可挂载')
  await button('提取文本').click()
  await check('已提取 64 句')
  await check('本作已译 2 句')
  await click('查看原文与译文')
  await page.locator('[data-test=dict-virtual-row]').first().waitFor()
  await check('已查看')
  await check('本作已译 2 句')
  await click('挂载译文')
  await check('已挂载')
  await check('卸载还原')
  const loader = join(games, renpy, 'game/00_nexttrans_loader.rpy')
  const dict = join(games, renpy, 'game/nexttrans_dict.zlib')
  assert.ok(existsSync(loader))
  const mounted = JSON.parse(inflateSync(readFileSync(dict)).toString())
  assert.ok(Object.keys(mounted).length > 0)
  console.log('mount entries', Object.keys(mounted).length, 'elapsed ms', Date.now() - started)
  await click('卸载还原')
  await check('曾成功挂载')
  await expect(button('卸载还原', guide)).toHaveCount(0)
  await button('启动原版', guide).waitFor()
  assert.ok(!existsSync(loader) && !existsSync(dict))
  await page.reload()
  await selectGame('ButterflySoup', '可挂载')
  await check('已查看')
  await check('曾成功挂载')
  await page.getByRole('tab', { name: '5. 导出与存档' }).click()
  await button('导出 .ntpack').click()
  await check('译文包已导出')
  const path = await guide.locator('p[title$=".ntpack"]').getAttribute('title')
  assert.ok(path.startsWith(projects))
  execFileSync(python, ['-c', `import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
 assert len(json.loads(z.read("entries.json"))) == json.loads(z.read("manifest.json"))["entries_count"] == 17`, path])
  console.log('ntpack 17 entries verified')
  await page.reload()
  await selectGame('ButterflySoup', '可挂载')
  await expect(guide.locator('p[title$=".ntpack"]')).toHaveAttribute('title', path)
  await expect(button('完成向导', guide)).toBeEnabled()
  await back()
  await selectGame('witchhouse', '离线提取')
  await button('提取文本').click()
  await check('已提取 967 句')
  await check('本作已译 0 句')
  await expect(button('挂载译文', guide)).toHaveCount(0)
  await expect(button('去导出', guide)).toHaveCount(0)
  await page.getByRole('tab', { name: '3. 校对工作台' }).click()
  await button('行动队列').click()
  await page.getByText('共 967 句', { exact: false }).waitFor()
  const queueRow = page.locator('.kt-border.flex.flex-wrap.items-center.gap-3.border-t').first()
  await queueRow.getByRole('button', { name: '完成', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '处理状态' })).toContainText('已完成 1')
  await button('重置筛选').click()
  const pendingRow = page.locator('.kt-border.flex.flex-wrap.items-center.gap-3.border-t').filter({ hasText: '待处理' }).first()
  await pendingRow.getByRole('button', { name: '忽略', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '处理状态' })).toContainText('已忽略 1')
  await verifyQueueRecovery()
  await click('导入现成词典')
  await button('确认导入词库').waitFor()
  await expect(button('应用词典并挂载')).toHaveCount(0)
  await back()
  await selectGame('godotpong', '离线提取')
  await button('提取文本').click()
  await check('提取到 0 句')
  await expect(button('完成向导', guide)).toBeEnabled()
  await back()
  await selectGame('true-remembrance', '离线提取（实验性）')
  await check('可尝试提取')
  await expect(button('暂不支持挂载')).toBeDisabled()
  await expect(button('暂不支持全自动流水线')).toBeDisabled()
  const encoding = page.getByRole('combobox', { name: '脚本编码' })
  await expect(encoding).toHaveValue('auto')
  await encoding.selectOption('utf-16-le')
  const extraction = page.waitForRequest(req => req.url().endsWith('/extract') && req.method() === 'POST')
  await button('提取文本').click()
  assert.equal((await extraction).postDataJSON().encoding, 'utf-16-le')
  const summary = page.getByRole('region', { name: '当前安装提取情况' })
  await expect(summary).toContainText('对白及旁白 5381 句', { timeout: 30000 })
  await expect(summary).toContainText('选项 0 条 · 词典 0 条')
  await expect(summary).toContainText('按钮提示 37 处')
  await expect(button('重新提取')).toBeEnabled()
  await expect(guide.getByRole('button', { name: /挂载/ })).toHaveCount(0)
  await click('查看原文与译文')
  await page.locator('[data-test=dict-virtual-row]').first().waitFor()
  await check('已查看')
  await click('去导出')
  await page.getByRole('checkbox', { name: /包含未翻译原文/ }).check()
  await button('导出 MTool JSON').click()
  const template = await guide.locator('p[title$=".json"]').getAttribute('title')
  assert.ok(template.startsWith(projects))
  const exported = JSON.parse(readFileSync(template, 'utf8').trim())
  assert.equal(Object.keys(exported).length, 5157)
  const ui = JSON.parse(readFileSync(join(dirname(template), 'ui_texts.json'), 'utf8'))
  assert.equal(ui.count, 37)
  assert.equal(ui.items.length, 37)
  assert.ok(ui.items.every(item => item.type === 'kirikiri_button_hint' && exported[item.text] === item.text))
  assert.equal(new Set(ui.items.map(item => item.text)).size, 11)
  await expect(button('完成向导', guide)).toBeEnabled()
  await click('图片 OCR')
  await page.setViewportSize({ width: 800, height: 600 })
  assert.ok(await guide.evaluate(el => el.scrollWidth <= el.clientWidth))
  await click('局内 OCR 伴随窗')
  await click('完成向导')
  await expect(guide).toHaveCount(0)
  await page.reload()
  await page.locator('article').first().waitFor()
  await expect(guide).toHaveCount(0)
  await page.close()
  page = await open()
  await page.locator('article').first().waitFor()
  await expect(page.getByRole('region', { name: '首次成功向导' })).toHaveCount(0)
  assert.deepEqual(errors, [])
  console.log('PASS: empty / skip / reopen / scan / view / mount / restore / export / offline / zero / OCR / nonempty')
} catch (error) {
  if (page && !page.isClosed()) console.log((await page.locator('body').innerText()).slice(0, 1200))
  throw error
} finally {
  await browser?.close()
  await vite?.close()
  if (api?.pid && api.exitCode === null) {
    const stopped = new Promise(resolve => api.once('exit', resolve))
    api.kill()
    await stopped
  }
  rmSync(temp, { force: true, recursive: true, maxRetries: 3 })
  assert.deepEqual(hashes(), original)
}
