<!--
views/system/Login.vue
登录 / 注册页（13 页之 1；V1.0.7 起同页双形态，不新增页面）。

演示要点：
- 4 个演示账号 2×2 等宽卡片，一键填充（密码统一 123456，见 README）；
- 注册只创建 CUSTOMER：不采集真实身份信息，角色由后端固定分配，
  前端传 role 无效；注册响应不含 Token，成功后自动调一次登录；
- 失败提示只说「用户名或密码错误」，不区分「用户不存在」与「密码错」，
  避免被用来枚举账号；
- 登录成功后按角色跳各自落地页（客户→申请列表，审核→待办，管理员→统计）。

视觉（V1.0.7 重做）：左右分栏，左区展示极光 / 网格 / 粒子 / 视差与教学指标，
右区毛玻璃表单卡；全部动效尊重 prefers-reduced-motion，纯 CSS + 极少量原生 JS，
不引第三方动画库（M10 已把主 chunk 压到 66 kB，不能倒退）。
-->
<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { login, register } from '@/api/auth'
import { useUserStore, landingPath } from '@/stores/user'

const router = useRouter()
const route = useRoute()
const user = useUserStore()

/** 当前形态：登录 / 注册，同一路由内切换，不新增公开路径。 */
const mode = ref<'login' | 'register'>('login')
const form = reactive({ username: '', password: '', confirmPassword: '' })
const loading = ref(false)
const error = ref<string | null>(null)
const showcase = ref<HTMLElement | null>(null)

/** 四个演示账号（角色固定，密码统一 123456，见 README）。 */
const demoAccounts = [
  { username: 'cust_demo', role: '客户', short: '客', color: '#38bdf8' },
  { username: 'reviewer_demo', role: 'KYC 审核员', short: '审', color: '#22d3ee' },
  { username: 'officer_demo', role: '合规主管', short: '合', color: '#fbbf24' },
  { username: 'admin_demo', role: '系统管理员', short: '管', color: '#a78bfa' },
]

/** 教学指标卡：全部标注教学模拟，避免出现「真实业务数据」的错觉。 */
const metrics = [
  { value: '14', label: '张业务表' },
  { value: '23', label: '条测试用例' },
  { value: '100%', label: '教学模拟数据' },
]

/** 打字机标语；reduced-motion 下直接显示全文，不做逐字动画。 */
const slogan = '把每一次审核，都留在可追溯的证据链上。'
const typed = ref('')
let typer: number | undefined

/** 切换形态时清空错误提示与确认密码，避免把上一形态的状态带过去。 */
function switchMode(next: 'login' | 'register'): void {
  if (mode.value === next) return
  mode.value = next
  error.value = null
  form.confirmPassword = ''
}

/** 一键填充演示账号（点击同时切回登录形态）。 */
function fill(account: { username: string }): void {
  switchMode('login')
  form.username = account.username
  form.password = '123456'
  error.value = null
}

/** 鼠标视差：把归一化坐标写进 CSS 变量，供左区光斑做轻微位移。 */
function onPointerMove(event: MouseEvent): void {
  const el = showcase.value
  if (!el || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const rect = el.getBoundingClientRect()
  el.style.setProperty('--mx', String((event.clientX - rect.left) / rect.width - 0.5))
  el.style.setProperty('--my', String((event.clientY - rect.top) / rect.height - 0.5))
}

/** 登录：成功后按角色落地；带 redirect 时优先回原页面。 */
async function handleLogin(): Promise<void> {
  error.value = null
  if (!form.username || !form.password) {
    error.value = '请填写用户名与密码'
    return
  }
  loading.value = true
  try {
    const result = await login(form.username, form.password)
    user.applyLogin(result)
    const redirect = route.query.redirect as string | undefined
    await router.push(redirect || landingPath(result.role))
    ElMessage.success(`登录成功：${result.role}`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '登录失败'
  } finally {
    loading.value = false
  }
}

/** 前端只做基础格式预校验，服务端仍是唯一判据（不在这里判定角色或权限）。 */
function validateRegister(): string | null {
  if (!/^[A-Za-z0-9_]{3,32}$/.test(form.username)) {
    return '用户名需为 3~32 位字母、数字或下划线'
  }
  if (form.password.length < 6) return '密码至少 6 位'
  if (form.password !== form.confirmPassword) return '两次输入的密码不一致'
  return null
}

/** 注册：成功后自动登录，让用户直接落到申请列表开始走流程。 */
async function handleRegister(): Promise<void> {
  error.value = null
  const invalid = validateRegister()
  if (invalid) {
    error.value = invalid
    return
  }
  loading.value = true
  try {
    await register(form.username, form.password, form.confirmPassword)
    // 注册接口不返回 Token：必须再走一次登录，角色仍由服务端签发。
    const result = await login(form.username, form.password)
    user.applyLogin(result)
    await router.push(landingPath(result.role))
    ElMessage.success('注册成功，已自动登录（角色：客户）')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '注册失败'
  } finally {
    loading.value = false
  }
}

/** 主按钮：按形态分发到登录或注册。 */
function submit(): void {
  if (mode.value === 'login') void handleLogin()
  else void handleRegister()
}

/** 按钮文案随形态变化，避免两颗按钮抢占卡片空间。 */
const submitLabel = computed(() => (mode.value === 'login' ? '登 录' : '注册并登录'))

onMounted(() => {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    typed.value = slogan
    return
  }
  // 轻量打字机：每 95ms 出一个字，到头即停；卸载时清理定时器。
  let index = 0
  typer = window.setInterval(() => {
    index += 1
    typed.value = slogan.slice(0, index)
    if (index >= slogan.length && typer !== undefined) {
      window.clearInterval(typer)
      typer = undefined
    }
  }, 95)
})

onUnmounted(() => {
  if (typer !== undefined) window.clearInterval(typer)
})
</script>

<template>
  <div class="auth-shell">
    <!-- 左：品牌展示区。极光 / 网格 / 光斑全是纯装饰 DOM，不承载业务信息。 -->
    <section ref="showcase" class="showcase" @mousemove="onPointerMove">
      <div class="aurora aurora-a" />
      <div class="aurora aurora-b" />
      <div class="grid-lines" />
      <div class="orb orb-a" />
      <div class="orb orb-b" />
      <div class="particles" />

      <div class="showcase-inner">
        <div class="brand-line">
          <div class="brand-logo">KYC</div>
          <span class="brand-version">教学模拟 v1.0</span>
        </div>

        <h1 class="hero-title">
          智能开户<span>与合规审核</span>
        </h1>
        <p class="hero-slogan">
          <span class="typed">{{ typed }}</span><span class="caret" />
        </p>
        <p class="hero-desc">
          LangGraph 工作流 · 两级人工审批 · 确定性风险规则 · 全链路可追溯。<br />
          全部为虚构数据与模拟接口，不接入任何真实核验或开户服务。
        </p>

        <div class="metrics">
          <div v-for="item in metrics" :key="item.label" class="metric-card">
            <div class="metric-value">{{ item.value }}</div>
            <div class="metric-label">{{ item.label }}</div>
          </div>
        </div>

        <div class="showcase-foot">TEACHING MOCK · 教学演示环境 · 非生产系统</div>
      </div>
    </section>

    <!-- 右：认证表单区（毛玻璃卡片） -->
    <section class="auth-pane">
      <div class="auth-card">
        <div class="card-head">
          <div class="card-kicker">KYC CONSOLE</div>
          <h2>{{ mode === 'login' ? '欢迎回来' : '创建演示账号' }}</h2>
          <p class="muted">
            {{ mode === 'login' ? '登录后进入与你角色对应的工作台' : '仅创建客户角色，不采集任何真实身份信息' }}
          </p>
        </div>

        <!-- 形态切换：滑块用 translateX 过渡，比两个按钮更省空间也更直观 -->
        <div class="tabs" role="tablist">
          <span class="tab-thumb" :class="{ 'is-register': mode === 'register' }" />
          <button class="tab" :class="{ active: mode === 'login' }" role="tab"
                  @click="switchMode('login')">登录</button>
          <button class="tab" :class="{ active: mode === 'register' }" role="tab"
                  @click="switchMode('register')">注册</button>
        </div>

        <Transition name="form-fade" mode="out-in">
          <el-form v-if="mode === 'login'" key="login" label-position="top"
                   class="auth-form" @submit.prevent="handleLogin">
            <el-form-item label="用户名">
              <el-input v-model="form.username" placeholder="如 cust_demo"
                        autocomplete="username" size="large" />
            </el-form-item>
            <el-form-item label="密码">
              <el-input v-model="form.password" type="password" show-password size="large"
                        autocomplete="current-password" @keyup.enter="handleLogin" />
            </el-form-item>
          </el-form>

          <el-form v-else key="register" label-position="top"
                   class="auth-form" @submit.prevent="handleRegister">
            <el-form-item label="用户名">
              <el-input v-model="form.username" placeholder="3~32 位字母 / 数字 / 下划线"
                        autocomplete="username" size="large" />
            </el-form-item>
            <el-form-item label="密码">
              <el-input v-model="form.password" type="password" show-password size="large"
                        autocomplete="new-password" />
            </el-form-item>
            <el-form-item label="确认密码">
              <el-input v-model="form.confirmPassword" type="password" show-password size="large"
                        autocomplete="new-password" @keyup.enter="handleRegister" />
            </el-form-item>
          </el-form>
        </Transition>

        <el-alert v-if="error" class="form-alert" type="error" :closable="false"
                  show-icon :title="error" />

        <!-- 渐变按钮 + 流光扫过：纯 CSS，不占 JS 主线程 -->
        <button class="submit-btn" :class="{ loading }" :disabled="loading" @click="submit">
          <span>{{ loading ? '处理中…' : submitLabel }}</span>
          <span class="shine" />
        </button>

        <!-- 演示账号：2×2 等宽网格，取代原先宽度不一的 flex 换行与白底 divider -->
        <div v-if="mode === 'login'" class="demo-block">
          <div class="demo-head"><span />演示账号（密码统一 123456）<span /></div>
          <div class="demo-grid">
            <button v-for="account in demoAccounts" :key="account.username"
                    class="demo-card" :style="{ '--role-color': account.color }"
                    type="button" @click="fill(account)">
              <span class="demo-avatar">{{ account.short }}</span>
              <span class="demo-text">
                <strong>{{ account.role }}</strong>
                <em class="mono">{{ account.username }}</em>
              </span>
              <span class="demo-arrow">→</span>
            </button>
          </div>
        </div>
        <p v-else class="register-note muted">
          注册后角色固定为「客户」，只能查看本人申请；审核与管理员账号请使用上方演示账号。
        </p>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ---------- 骨架：左展示 / 右表单，窄屏只保留表单 ---------- */

.auth-shell {
  --mx: 0;
  --my: 0;
  display: flex;
  min-height: 100vh;
  background: #0b1526;
}

.showcase {
  position: relative;
  flex: 0 0 55%;
  overflow: hidden;
  color: #eaf2ff;
  background: linear-gradient(150deg, #0c1830 0%, #122a4d 45%, #0b2038 100%);
}

.auth-pane {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px;
  background:
    radial-gradient(600px 400px at 20% 10%, rgba(37, 99, 235, 0.12), transparent 65%),
    #0e1a2e;
}

/* ---------- 左区特效层（全部 pointer-events:none，纯装饰） ---------- */

.aurora,
.orb,
.grid-lines,
.particles {
  position: absolute;
  pointer-events: none;
}

.aurora {
  width: 150%;
  height: 150%;
  filter: blur(2px);
}

.aurora-a {
  background: linear-gradient(115deg, #1d4ed8 0%, #0e7490 42%, transparent 72%);
  opacity: 0.42;
  animation: aurora-drift 38s ease-in-out infinite alternate;
}

.aurora-b {
  background: radial-gradient(45% 38% at 72% 68%, rgba(34, 211, 238, 0.30), transparent 70%);
  animation: aurora-pulse 15s ease-in-out infinite alternate;
}

/* 网格线：两层细渐变叠加，缓慢平移产生「数据空间」感 */
.grid-lines {
  inset: -20%;
  opacity: 0.16;
  background-image:
    linear-gradient(rgba(125, 211, 252, 0.35) 1px, transparent 1px),
    linear-gradient(90deg, rgba(125, 211, 252, 0.35) 1px, transparent 1px);
  background-size: 46px 46px;
  mask-image: linear-gradient(160deg, #000 10%, transparent 85%);
  animation: grid-shift 24s linear infinite;
}

.orb {
  border-radius: 50%;
  filter: blur(70px);
  opacity: 0.38;
}

.orb-a {
  width: 360px;
  height: 360px;
  background: #2563eb;
  top: -110px;
  left: -70px;
  transform: translate(calc(var(--mx) * 26px), calc(var(--my) * 26px));
  animation: orb-float 20s ease-in-out infinite alternate;
}

.orb-b {
  width: 300px;
  height: 300px;
  background: #06b6d4;
  bottom: -90px;
  right: -50px;
  transform: translate(calc(var(--mx) * -22px), calc(var(--my) * -22px));
  animation: orb-float 25s ease-in-out infinite alternate-reverse;
}

/* 粒子：多层 radial-gradient 小点，靠背景位移缓慢上浮 */
.particles {
  inset: 0;
  opacity: 0.5;
  background-image:
    radial-gradient(2px 2px at 12% 28%, rgba(255, 255, 255, 0.7), transparent),
    radial-gradient(2px 2px at 34% 68%, rgba(125, 211, 252, 0.8), transparent),
    radial-gradient(1.5px 1.5px at 62% 18%, rgba(255, 255, 255, 0.6), transparent),
    radial-gradient(2px 2px at 78% 52%, rgba(34, 211, 238, 0.7), transparent),
    radial-gradient(1.5px 1.5px at 88% 82%, rgba(255, 255, 255, 0.5), transparent);
  background-size: 100% 100%;
  animation: particles-rise 18s linear infinite;
}

.showcase-inner {
  position: relative;
  z-index: 2;
  height: 100%;
  padding: 54px 56px 40px;
  display: flex;
  flex-direction: column;
}

.brand-line {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-logo {
  width: 52px;
  height: 52px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 14px;
  font-size: 17px;
  font-weight: 800;
  letter-spacing: 2px;
  color: #fff;
  background: var(--kyc-brand-grad);
  box-shadow: 0 8px 26px rgba(6, 182, 212, 0.4);
  animation: logo-breathe 5s ease-in-out infinite;
}

.brand-version {
  font-size: 11px;
  letter-spacing: 1px;
  color: #7dd3fc;
  border: 1px solid rgba(125, 211, 252, 0.4);
  border-radius: 999px;
  padding: 3px 10px;
  background: rgba(14, 165, 233, 0.1);
}

.hero-title {
  margin: auto 0 0;
  font-size: clamp(34px, 3.4vw, 52px);
  font-weight: 800;
  line-height: 1.25;
  letter-spacing: 2px;
}

.hero-title span {
  display: block;
  background: linear-gradient(90deg, #7dd3fc, #22d3ee 60%, #a78bfa);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  -webkit-text-fill-color: transparent;
}

.hero-slogan {
  min-height: 30px;
  margin: 18px 0 12px;
  font-size: 16px;
  color: #c7dbf5;
  letter-spacing: 1px;
}

.caret {
  display: inline-block;
  width: 2px;
  height: 17px;
  margin-left: 3px;
  vertical-align: -3px;
  background: #22d3ee;
  animation: caret-blink 1s steps(2, start) infinite;
}

.hero-desc {
  max-width: 470px;
  margin: 0;
  font-size: 13px;
  line-height: 1.9;
  color: #93a9c8;
}

.metrics {
  display: flex;
  gap: 12px;
  margin: 34px 0 28px;
}

.metric-card {
  min-width: 116px;
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.06);
  backdrop-filter: blur(10px);
  transition: transform var(--kyc-dur-fast) ease, border-color var(--kyc-dur-fast) ease;
  animation: card-float 6s ease-in-out infinite alternate;
}

.metric-card:nth-child(2) { animation-delay: -2s; }
.metric-card:nth-child(3) { animation-delay: -4s; }

.metric-card:hover {
  transform: translateY(-4px);
  border-color: rgba(34, 211, 238, 0.55);
}

.metric-value {
  font-size: 24px;
  font-weight: 800;
  background: linear-gradient(90deg, #7dd3fc, #22d3ee);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  -webkit-text-fill-color: transparent;
}

.metric-label {
  font-size: 11px;
  color: #9fb6d4;
}

.showcase-foot {
  margin-top: auto;
  font-size: 11px;
  letter-spacing: 1.5px;
  color: #6f89ab;
}

/* ---------- 右：毛玻璃表单卡 ---------- */

.auth-card {
  position: relative;
  width: 100%;
  max-width: 430px;
  padding: 32px 32px 28px;
  border-radius: 18px;
  border: 1px solid rgba(255, 255, 255, 0.22);
  background: rgba(255, 255, 255, 0.93);
  backdrop-filter: blur(20px);
  box-shadow: 0 26px 70px rgba(3, 10, 24, 0.55);
  animation: card-in 0.5s ease-out;
}

/* 顶部渐变流光描边：伪元素不占布局 */
.auth-card::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 18px;
  padding: 2px;
  background: linear-gradient(120deg, rgba(37, 99, 235, 0.7), rgba(6, 182, 212, 0.5), transparent 60%);
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  pointer-events: none;
}

.card-kicker {
  font-size: 10px;
  letter-spacing: 3px;
  font-weight: 700;
  color: var(--kyc-brand);
}

.card-head h2 {
  margin: 8px 0 4px;
  font-size: 23px;
  font-weight: 700;
}

.card-head p {
  margin: 0;
  font-size: 12px;
}

/* ---------- 形态切换滑块 ---------- */

.tabs {
  position: relative;
  display: grid;
  grid-template-columns: 1fr 1fr;
  margin: 22px 0 20px;
  padding: 4px;
  border-radius: 10px;
  background: #eef2f9;
}

.tab {
  position: relative;
  z-index: 2;
  padding: 8px 0;
  border: 0;
  background: transparent;
  font-size: 14px;
  font-weight: 600;
  color: #7a869c;
  cursor: pointer;
  transition: color var(--kyc-dur-fast) ease;
}

.tab.active { color: #fff; }

.tab-thumb {
  position: absolute;
  top: 4px;
  left: 4px;
  width: calc(50% - 4px);
  height: calc(100% - 8px);
  border-radius: 8px;
  background: var(--kyc-brand-grad);
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.3);
  transition: transform var(--kyc-dur) cubic-bezier(0.4, 0, 0.2, 1);
}

.tab-thumb.is-register { transform: translateX(100%); }

/* ---------- 表单 ---------- */

.auth-form :deep(.el-input__wrapper) {
  transition: box-shadow var(--kyc-dur-fast) ease;
}

.auth-form :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px var(--kyc-brand-2) inset, 0 0 0 3px rgba(6, 182, 212, 0.14);
}

.form-alert { margin-bottom: 14px; }

/* 主按钮：渐变底 + 悬浮辉光 + 流光扫过 */
.submit-btn {
  position: relative;
  width: 100%;
  height: 44px;
  overflow: hidden;
  border: 0;
  border-radius: 9px;
  color: #fff;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 4px;
  cursor: pointer;
  background: var(--kyc-brand-grad);
  transition: transform var(--kyc-dur-fast) ease, box-shadow var(--kyc-dur-fast) ease;
}

.submit-btn:hover:not(:disabled) {
  transform: translateY(-2px);
  box-shadow: 0 10px 26px rgba(6, 182, 212, 0.45);
}

.submit-btn:disabled { opacity: 0.7; cursor: wait; }

.shine {
  position: absolute;
  top: 0;
  left: -60%;
  width: 40%;
  height: 100%;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.38), transparent);
  transform: skewX(-20deg);
  animation: shine-sweep 4.5s ease-in-out infinite;
}

/* ---------- 演示账号 2×2 等宽卡片 ---------- */

.demo-block { margin-top: 24px; }

.demo-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  font-size: 11px;
  color: #8a94a6;
  white-space: nowrap;
}

/* 自定义细线替代 el-divider：白底文字块在毛玻璃卡片上非常突兀 */
.demo-head span {
  flex: 1;
  height: 1px;
  background: linear-gradient(90deg, transparent, #d8dfea 30%, #d8dfea 70%, transparent);
}

.demo-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}

.demo-card {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  padding: 9px 10px;
  border: 1px solid #e3e9f2;
  border-radius: 10px;
  background: #fff;
  text-align: left;
  cursor: pointer;
  transition: all var(--kyc-dur-fast) ease;
}

.demo-card:hover {
  transform: translateY(-2px);
  border-color: var(--role-color);
  box-shadow: 0 6px 16px rgba(15, 35, 92, 0.12);
}

.demo-avatar {
  flex: 0 0 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 700;
  color: #fff;
  background: var(--role-color);
}

.demo-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.35;
}

.demo-text strong {
  font-size: 12px;
  color: #303a4d;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.demo-text em {
  font-style: normal;
  font-size: 10px;
  color: #9098a8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.demo-arrow {
  margin-left: auto;
  font-size: 14px;
  color: #b3bccb;
  transition: transform var(--kyc-dur-fast) ease, color var(--kyc-dur-fast) ease;
}

.demo-card:hover .demo-arrow {
  transform: translateX(3px);
  color: var(--role-color);
}

.register-note {
  margin: 18px 0 0;
  font-size: 11px;
  line-height: 1.7;
  text-align: center;
}

/* ---------- 形态切换过渡 ---------- */

.form-fade-enter-active,
.form-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.form-fade-enter-from { opacity: 0; transform: translateX(10px); }
.form-fade-leave-to { opacity: 0; transform: translateX(-10px); }

/* ---------- 动画 keyframes ---------- */

@keyframes aurora-drift {
  from { transform: translate(-7%, -5%) rotate(0deg); }
  to { transform: translate(6%, 7%) rotate(5deg); }
}

@keyframes aurora-pulse {
  from { opacity: 0.35; transform: scale(1); }
  to { opacity: 0.75; transform: scale(1.18); }
}

@keyframes grid-shift {
  from { transform: translate(0, 0); }
  to { transform: translate(46px, 46px); }
}

@keyframes particles-rise {
  from { transform: translateY(0); opacity: 0.5; }
  to { transform: translateY(-40px); opacity: 0.15; }
}

@keyframes orb-float {
  from { transform: translate(0, 0) scale(1); }
  to { transform: translate(50px, 36px) scale(1.12); }
}

@keyframes logo-breathe {
  0%, 100% { box-shadow: 0 8px 26px rgba(6, 182, 212, 0.35); }
  50% { box-shadow: 0 8px 38px rgba(6, 182, 212, 0.65); }
}

@keyframes card-float {
  from { transform: translateY(0); }
  to { transform: translateY(-6px); }
}

@keyframes caret-blink {
  to { opacity: 0; }
}

@keyframes shine-sweep {
  0%, 60% { left: -60%; }
  100% { left: 130%; }
}

@keyframes card-in {
  from { opacity: 0; transform: translateY(16px) scale(0.98); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

/* ---------- 响应式与无障碍 ---------- */

@media (max-width: 1023px) {
  .showcase { display: none; }
  .auth-pane { padding: 24px; }
}

@media (max-width: 480px) {
  .auth-card { padding: 24px 20px; }
  .demo-grid { grid-template-columns: 1fr; }
}

/* 尊重系统「减少动态效果」：关掉所有循环动画与过渡，静态画面仍完整可读 */
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation: none !important;
    transition: none !important;
  }
}
</style>
