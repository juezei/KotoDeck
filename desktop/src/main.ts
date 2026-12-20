import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import OverlayApp from './OverlayApp.vue'
import './style.css'

const isOverlay = new URLSearchParams(window.location.search).get('mode') === 'overlay'
const app = createApp(isOverlay ? OverlayApp : App)
app.use(createPinia())
app.mount('#app')

if (!isOverlay && typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window) {
  requestAnimationFrame(() => {
    import('@tauri-apps/api/core')
      .then(({ invoke }) => invoke('show_main_window_ready'))
      .catch(() => {})
  })
}
