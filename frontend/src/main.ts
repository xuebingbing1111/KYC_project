/*
main.ts
应用入口：装配 Pinia、路由与全局样式。

Element Plus 采用**按需引入**（2026-11-11 由全量改为按需，消除 883 kB 大 chunk 警告）：
- 模板组件（<el-button> 等）由 vite.config.ts 的 unplugin-vue-components 解析器自动引入；
- 脚本里显式导入的 ElMessage / ElMessageBox 属于「函数式组件」，模板解析器管不到，
  它们的**样式**必须在这里手动引入，否则消息弹层没有外观；
- 中文语言包不再走 app.use(ElementPlus, { locale })，改由 App.vue 的 <el-config-provider> 提供；
- 菜单图标不再全局注册（那会把整套图标打进包里），改为 AppLayout 里按路由用到的 9 个显式导入。
*/
import './styles/tokens.css'
import './styles/layout.css'

// 函数式组件的样式（组件本体在各页面 import { ElMessage } from 'element-plus' 时按需打包）。
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'

const app = createApp(App)

app.use(createPinia())
app.use(router)

app.mount('#app')
