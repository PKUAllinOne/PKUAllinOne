import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// 开发：npm run dev 起 5173，/api 代理到本机 FastAPI（uvicorn 8000）
// 放映：npm run build 产出 dist/，由 server/api/main.py 作为静态资源返回
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
