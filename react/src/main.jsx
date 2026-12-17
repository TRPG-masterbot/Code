// 시작점: 소리 엔진(window.Sound)을 먼저 준비하고 App을 그린다
// StrictMode는 쓰지 않는다: 개발 중 효과를 두 번 실행해 메뉴 영상·서버 요청이 겹치기 때문 (기존 화면과 동작을 같게)
import { createRoot } from 'react-dom/client'
import './audio.js'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(<App />)
