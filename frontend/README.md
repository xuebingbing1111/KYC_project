# frontend（Vue 3 前端）

本目录是 KYC 系统的前端工程（Vue 3 + TypeScript + Vite + Element Plus）。

- **启动与完整说明见仓库根目录 [`README.md`](../README.md)**，这里不重复。
- 常用命令（在本目录执行）：

```bash
npm install        # 安装依赖（需 Node.js 22+）
npm run dev        # 开发服务器 http://localhost:5173，/api 自动代理到后端 8000
npm run build      # 类型检查 + 生产构建
npm run test:run   # vitest 单元测试
```

目录速览：

| 路径 | 作用 |
|---|---|
| `src/api/` | 后端接口封装（axios 拦截器统一注入 Token、处理 401） |
| `src/views/` | 15 个页面：客户 5 / 审核 4 / 系统 6（含登录、403、基线说明） |
| `src/components/` | StatusTag、RiskBadge、TimelineList、DecisionPanel 等复用组件 |
| `src/constants/status.ts` | 7 个状态域的文案与颜色映射（唯一来源） |
| `src/router/` | 路由与按角色守卫（前端只做体验，真正鉴权在后端） |
| `public/teaching-samples/` | 教学模拟样张，资料上传页可下载（虚构数据） |
| `scripts/capture_screenshots.mjs` | 可选：用本机 Chrome 生成 13 页运行截图 |

> 注意：`src/components.d.ts` 由 `unplugin-vue-components` 在构建时自动生成，已加入 `.gitignore`，不需要提交。
