import { defineAsyncComponent, defineComponent, h, type AsyncComponentLoader, type Component } from 'vue'

const AsyncLoadingView = defineComponent({
  name: 'AsyncLoadingView',
  setup() {
    return () =>
      h(
        'div',
        { class: 'kt-text-muted flex min-h-[180px] items-center justify-center gap-2 text-xs' },
        [
          h('span', {
            class: 'inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-[var(--border-strong)] border-t-[var(--accent)]',
          }),
          h('span', '正在加载页面…'),
        ],
      )
  },
})

const AsyncErrorView = defineComponent({
  name: 'AsyncErrorView',
  props: {
    error: { type: [Object, Error, String], default: null },
  },
  setup(props) {
    return () => {
      const msg =
        props.error instanceof Error
          ? props.error.message
          : typeof props.error === 'string'
            ? props.error
            : '页面模块加载失败，请重试'
      return h(
        'div',
        {
          class:
            'kt-surface kt-border mx-auto my-8 flex max-w-md flex-col items-center gap-3 rounded-xl border p-6 text-center',
        },
        [
          h('div', { class: 'text-sm font-semibold text-[var(--text-primary)]' }, '页面加载失败'),
          h('div', { class: 'kt-text-muted text-xs break-all' }, msg),
          h(
            'button',
            {
              type: 'button',
              class:
                'kt-accent-btn rounded-lg px-3.5 py-1.5 text-xs font-medium transition-opacity hover:opacity-90',
              onClick: () => window.location.reload(),
            },
            '刷新重试',
          ),
        ],
      )
    }
  },
})

export function namedAsync<T extends Component>(name: string, loader: AsyncComponentLoader<T>): T {
  const asyncComp = defineAsyncComponent({
    loader,
    loadingComponent: AsyncLoadingView,
    errorComponent: AsyncErrorView,
    delay: 150,
    timeout: 15000,
    onError(_error, retry, fail, attempts) {
      if (attempts <= 2) {
        setTimeout(retry, 300 * attempts)
      } else {
        fail()
      }
    },
  })
  return Object.assign(asyncComp, { name }) as unknown as T
}
