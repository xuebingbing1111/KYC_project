import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'
// 按需引入 Element Plus：模板里写 <el-xxx>，构建时由 Components 解析器
// 只打包用到的组件与对应样式（替代 main.ts 的全量 app.use + dist/index.css）。
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    vueDevTools(),
    Components({
      // 生成全局组件类型声明，让 vue-tsc 认识按需解析出来的 el-xxx 模板标签。
      dts: 'src/components.d.ts',
      resolvers: [ElementPlusResolver()],
    }),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    // 开发期把 /api 转发到后端；前端代码统一写相对路径 /api/...，
    // 这样打包后同域部署不用改前缀，也不需要再维护一套 CORS 配置。
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
