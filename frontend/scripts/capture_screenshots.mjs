/*
scripts/capture_screenshots.mjs
把 13 页逐页截图，供 README / 答辩材料 / 验收留档使用。

为什么需要它：验收标准里「三场景可演示」要求有截图证据，
手工截图容易漏页、也难复现。这个脚本用 headless Chrome 跑一遍，
页面数据是**真实后端**返回的，不是 mock。

前置：
1. 后端在 127.0.0.1:8000 运行（uvicorn backend.main:app）；
2. 前端 dev server 在 127.0.0.1:5173 运行（npm run dev）；
3. 本机装有 Chrome（路径见 CHROME_CANDIDATES）。

用法（在 frontend 目录）：
    node scripts/capture_screenshots.mjs
输出：../docs/screenshots/*.png
*/
import { existsSync } from 'node:fs'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

import puppeteer from 'puppeteer-core'

const BASE = 'http://127.0.0.1:5173'
const API = 'http://127.0.0.1:8000'
// 前端目录已扁平化为 frontend/，因此仓库根是上一级（而非原来的两级）。
const OUT_DIR = path.resolve(process.cwd(), '../docs/screenshots')

// 本机可能的浏览器路径：优先 Chrome，退到 Edge（Windows 自带）。
const CHROME_CANDIDATES = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
]

/** 调登录接口拿 Token（与前端走同一个接口，保证角色是服务端判定的）。 */
async function login(username) {
  const response = await fetch(`${API}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password: '123456' }),
  })
  const body = await response.json()
  return body.data
}

/** 把登录态写进 localStorage（key 与 utils/session.ts 保持一致）。 */
async function applySession(page, session) {
  await page.evaluate((data) => {
    localStorage.setItem('kyc_token', data.access_token)
    localStorage.setItem('kyc_role', data.role)
    localStorage.setItem('kyc_user_id', data.user_id)
  }, session)
}

/** 打开某路径并截图（等网络空闲 + 渲染稳定，避免截到骨架屏）。 */
async function shot(page, urlPath, fileName) {
  await page.goto(`${BASE}${urlPath}`, { waitUntil: 'networkidle2' })
  await new Promise((resolve) => setTimeout(resolve, 2500))
  await page.screenshot({ path: path.join(OUT_DIR, fileName), fullPage: true })
  console.log('captured', fileName)
}

/** 主流程：登录三种角色，逐页截图。 */
async function main() {
  await mkdir(OUT_DIR, { recursive: true })

  // 逐个探测，找不到就明确报错（headless 启动失败的信息很难看懂，这里提前拦）。
  const executablePath = CHROME_CANDIDATES.find((item) => existsSync(item))
  if (!executablePath) {
    throw new Error(`未找到 Chrome/Edge，请安装后重试：${CHROME_CANDIDATES.join(' 或 ')}`)
  }

  const browser = await puppeteer.launch({
    executablePath,
    headless: 'new',
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--lang=zh-CN'],
  })
  const page = await browser.newPage()
  await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })

  const customer = await login('cust_demo')
  const reviewer = await login('reviewer_demo')
  const admin = await login('admin_demo')

  // 1) 公开产品门户 + 登录页（无登录态）
  // M12 新增 /portal：未登录先看到的能力介绍页，不展示业务数据。
  await page.goto(`${BASE}/portal`, { waitUntil: 'networkidle2' })
  await new Promise((resolve) => setTimeout(resolve, 1200))
  await page.screenshot({ path: path.join(OUT_DIR, '00-portal.png'), fullPage: true })
  console.log('captured 00-portal.png')

  await page.goto(`${BASE}/login`, { waitUntil: 'networkidle2' })
  await new Promise((resolve) => setTimeout(resolve, 800))
  await page.screenshot({ path: path.join(OUT_DIR, '01-login.png'), fullPage: false })
  console.log('captured 01-login.png')

  // 2) 客户端 5 页
  await applySession(page, customer)
  await shot(page, '/applications', '02-customer-list.png')
  await shot(page, '/applications/new', '03-customer-form.png')

  // 取一条客户自己的申请：优先取已完成（有结论 + 账户）的，其次取任意一条。
  const apps = await fetch(`${API}/api/kyc/applications?page=1&page_size=20`, {
    headers: { Authorization: `Bearer ${customer.access_token}` },
  }).then((response) => response.json()).then((body) => body.data.items)
  const finished = apps.find((item) => item.final_decision) ?? apps[0]
  const draft = apps.find((item) => item.status === 'DRAFT') ?? finished

  await shot(page, `/applications/${draft.application_id}/documents`, '04-customer-documents.png')
  await shot(page, `/applications/${finished.application_id}/progress`, '05-customer-progress.png')
  await shot(page, `/applications/${finished.application_id}/result`, '06-customer-result.png')

  // 3) 审核端 2 页（待办 + 工作台）
  await applySession(page, reviewer)
  await shot(page, '/reviews', '07-review-queue.png')

  const pending = await fetch(`${API}/api/kyc/reviews/pending`, {
    headers: { Authorization: `Bearer ${reviewer.access_token}` },
  }).then((response) => response.json()).then((body) => body.data.items)
  const task = pending.find((item) => item.allowed_decisions.length > 0) ?? pending[0]
  if (task) await shot(page, `/reviews/${task.task_id}`, '08-review-workbench.png')
  await shot(page, '/reviews/history', '09-review-history.png')

  // 4) 管理端 3 页 + 基线说明
  await applySession(page, admin)
  await shot(page, '/statistics', '10-admin-statistics.png')
  await shot(page, '/audit-logs', '11-admin-audit.png')
  await shot(page, '/users', '12-admin-users.png')
  await shot(page, '/baseline', '13-baseline.png')

  // 5) M12 新增：个人中心 /me（用客户身份，展示头像与本人申请概览）
  await applySession(page, customer)
  await shot(page, '/me', '14-profile.png')

  await browser.close()
}

main().catch((error) => {
  console.error('截图失败：', error)
  process.exitCode = 1
})
