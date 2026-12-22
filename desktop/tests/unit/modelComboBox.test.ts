// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { mount } from '@vue/test-utils'
import ModelComboBox from '@/views/settings/ModelComboBox.vue'

test('ModelComboBox 替换 datalist：有文本时仍可点击箭头展开全部模型并选择', async () => {
  const w = mount(ModelComboBox, {
    props: {
      modelValue: 'gpt-4o-mini',
      models: ['gemini-3.1-pro', 'deepseek-chat', 'gpt-4o-mini'],
    },
  })

  expect(w.find('datalist').exists()).toBe(false)
  expect(w.find('[role="listbox"]').exists()).toBe(false)

  await w.get('button[aria-label="展开模型列表"]').trigger('click')
  const options = w.findAll('[role="option"]')
  expect(options.length).toBe(3)
  expect(w.text()).toContain('gemini-3.1-pro')

  await options[0].trigger('mousedown')
  expect(w.emitted('update:modelValue')?.[0]).toEqual(['gemini-3.1-pro'])
  expect(w.find('[role="listbox"]').exists()).toBe(false)
  w.unmount()
})
