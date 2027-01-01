# 当前状态

核对日期为 2027-01-01，源码基点为 `7e71589`。先用 `git status -sb` 和 `git log -1 --oneline` 看本地现场。若不同，只将下列内容当作上次快照，按[维护协议](MAINTENANCE.md)复核差异。版本、任务勾选和交付结论以[进度总表](../../PROGRESS.md)及其证据为准。

- **代码基线**　六处版本文件一致为 `0.20.43`。本地标签 `v0.20.43` 位于 `bf21e2a`。其后两次提交做了仓库盘点、归档、回归测试分组和 Generic / NScripter 共用 MTool 导出。不要用版本号代替提交号。
- **下一项**　无指定任务时，先核对待办首项「词库代码分组评估」。先查旧导入路径、共享锁和打包收集，范围是评估。D1 局内显示与存读档、英文界面增量接入、D3 第二款可读正例等按总表跟踪。
- **验收边界**　[最近完整检查记录](../archive/REPOSITORY_CLEANUP_2027-01-01.md)包含 16 项 Python 跳过。目标安装版、真实库与局内验收由 Muse 负责。[固定输入](../../测试/官中对照试验/README.md)仍有 6 份分母待核，静态抓取率不能外推到实玩全文。
- **容易沿用的旧口径**　[ADR-013](../DECISIONS.md#adr-013中文有无来源标签统一词库与独立抓取率口径)仅取代 ADR-011 的按来源裁剪规则。全部工作台入口常开，译名分档仍有效。导入、存档布局和任务语义有[已知偏差](DRIFT.md)。

## 只取当前区段

在仓库根目录用 PowerShell 按标题读取，再用实际任务词定位相关日志。找不到标题时检查总表是否改名。

```powershell
$readSection = $false
Get-Content -LiteralPath PROGRESS.md -Encoding utf8 | ForEach-Object {
    if ($_ -match '^## ') { $readSection = $_ -match '^## (当前状态|待推进任务池)' }
    if ($readSection) { $_ }
}
```

并行会话先核对 `git worktree list` 和任务卡。只由当批整合者在重要状态改变时刷新本页。
