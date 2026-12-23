/** 简体中文基础词条（供后续增量国际化复用，新增页面/组件可直接接入 t()）。 */
export const zhCNMessages = {
  'nav.library': '游戏库',
  'nav.tasks': '任务中心',
  'nav.saves': '存档中心',
  'nav.settings': '设置',
  'common.save': '保存',
  'common.cancel': '取消',
  'common.confirm': '确认',
  'common.close': '关闭',
  'common.search': '搜索',
  'common.refresh': '刷新',
  'common.loading': '加载中...',
  'library.launch': '开始游戏',
  'library.scan': '扫描游戏目录',
  'library.addGame': '添加游戏',
  'library.totalCount': '共 {count} 款作品',
  'settings.uiLanguage': '界面语言',
  'settings.uiLanguageAuto': '跟随系统',
} as const

export type MessageKey = keyof typeof zhCNMessages
