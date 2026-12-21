import { invoke } from '@tauri-apps/api/core'
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import './style.css'

const isOverlay = new URLSearchParams(window.location.search).get('mode') === 'overlay'

async function bootstrap() {
  const rootMod = isOverlay ? await import('./OverlayApp.vue') : await import('./App.vue')
  const app = createApp(rootMod.default)
  app.use(createPinia())
  app.mount('#app')

  if (!isOverlay && typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window) {
    requestAnimationFrame(() => {
      invoke('show_main_window_ready').catch(() => {})
    })
  }
}

void bootstrap()
