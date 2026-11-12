/*
vitest.config.ts
前端单测配置（M9 引入）。

范围很克制：只测「纯逻辑与契约」—— 响应拆包、路由守卫、状态映射、
决定区必填校验、结果页两块并存的渲染。
不测像素、不测 Element Plus 内部行为、不引入浏览器端 E2E（时间预算不够，
三场景改用人工清单 + 截图，见 PLAN_M9 §七）。
*/
import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    // jsdom 提供 localStorage / document，守卫与存储逻辑才有得测。
    environment: 'jsdom',
    globals: true,
    include: ['src/**/__tests__/*.spec.ts'],
  },
})
