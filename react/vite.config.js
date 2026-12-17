import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 빌드 결과(out/)를 web/server.py가 그대로 보여 준다 (react/out/index.html이 있으면 server.launch가 자동으로 이쪽을 연다).
// 폴더 이름이 dist/·build/가 아닌 이유: 저장소 .gitignore(파이썬 기본 틀)가 그 이름을 무시해서 git에 안 올라간다.
export default defineConfig({
  plugins: [react()],
  base: "./",                      // 파일 경로를 상대 경로로 (기존 web/처럼 어느 주소에서 열어도 동작)
  build: { outDir: "out", assetsDir: "js" },   // 변환한 JS는 out/js/에 (그림 폴더 assets/와 안 섞이게)
  server: {
    // npm run dev로 볼 때: /api 요청은 로컬에서 켠 게임 서버(server.launch 기본 8000번)로 넘긴다
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
})
