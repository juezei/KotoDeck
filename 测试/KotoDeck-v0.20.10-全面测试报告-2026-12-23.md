# KotoDeck v0.20.10 全面测试报告（2026-12-23）

## 虚拟机
- Python 310 项 0 败（skipped 4），Vitest 61/61
- 吉里吉里/NScripter 已识别，中文说明明确
- Nothing 判 rpgmaker（VM），Christmas/Godot 0 句原因细化

## 真机 v0.20.10（库重扫 57 款）
- 56/57 ✅ 扫到，标注暂不支持提取可用 OCR
- 60 ✅ Christmas/Sky 不再归并
- 61 ✅ 中文名不再错成父目录
- 58 ✅ Butterfly 挂载启动不崩
- 62 ❌ Nothing 真机仍 generic（VM 已对，真机扫盘路径不一致）
- 59 ❌ Sky 仍启动失败无窗口，UI 无报错，日志有 rc=1 未透传
- 52 ❌ 单次截屏 OCR 仍静默空白；日志不再为空 ✅
- 连续 OCR 框选遮罩覆盖全屏，agent 输入被挡，拖拽高亮/取消按钮/Esc/右键无法替验，需物理操作；封面框选未测成
- 搜索容错 ✅ MadFather

## 新问题
- 63 扫盘失败静默无提示（PermissionError 读 meta.json，界面显示 0）
- 64 卸载残留 nexttrans_missed.json，零残留不彻底；挂载空词库覆盖率显示 100% 误导
