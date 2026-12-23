/**
 * 中文搜索离线归一化工具（零第三方依赖）：
 * 1. 日文新字/旧字 & 繁体汉字 -> 常用简体折算（如 時姦勇者 -> 时奸勇者、清掃員伝説 -> 清扫员传说、闇营业 -> 暗营业）
 * 2. 基于内置 Intl.Collator('zh-Hans-CN') 拼音排序提取简体汉字拼音首字母（如 夏日狂想曲 -> xrkxq）
 */

// 空格分隔的「异体/繁/日汉字 + 简体汉字」双字对，彻底避免索引错位
const TRAD_JP_TO_SIMP_LIST = [
  '時时 掃扫 伝传 傳传 説说 說说 闇暗 腦脑 脳脑 惡恶 悪恶 學学 園园 無无 島岛 國国 愛爱 夢梦 藥药 薬药',
  '師师 術术 騎骑 開开 記记 戰战 戦战 雙双 売卖 賣卖 視视 寫写 眞真 實实 體体 氣气 龍龙 劍剑 剣剑 聖圣',
  '櫻樱 桜樱 戀恋 変变 變变 與与 爲为 為为 會会 發发 発发 廣广 広广 東东 車车 門门 間间 關关 関关 雲云',
  '電电 風风 飛飞 馬马 鳥鸟 魚鱼 點点 齒齿 歯齿 齊齐 斉齐 續续 続续 編编 畫画 圖图 図图 館馆 機机 樂乐',
  '楽乐 聲声 語语 話话 讀读 読读 買买 貝贝 財财 貨货 貴贵 費费 資资 賞赏 賢贤 質质 賴赖 頼赖 贈赠 贏赢',
  '紅红 約约 級级 紀纪 純纯 紙纸 紛纷 紋纹 納纳 紐纽 線线 組组 細细 終终 結结 絕绝 絶绝 絡络 給给 統统',
  '絲丝 經经 経经 維维 綱纲 網网 綿绵 緊紧 總总 総总 綠绿 緑绿 緒绪 練练 繪绘 絵绘 繼继 継继 績绩 織织',
  '繞绕 職职 聽听 聴听 聯联 脅胁 脫脱 脹胀 膩腻 臉脸 臟脏 臓脏 臨临 舉举 挙举 舊旧 艦舰 艙舱 艱艰 藝艺',
  '芸艺 節节 蘇苏 蘭兰 處处 処处 虛虚 號号 虜虏 蟲虫 衛卫 補补 裝装 裏里 製制 複复 襲袭 見见 規规 覺觉',
  '覚觉 覽览 覧览 親亲 觀观 観观 觸触 計计 訂订 認认 討讨 讓让 譲让 訓训 議议 講讲 許许 論论 設设 訪访',
  '証证 證证 評评 詞词 詢询 試试 詩诗 誠诚 誕诞 該该 詳详 誤误 誘诱 請请 諾诺 調调 談谈 謀谋 謎谜 謝谢',
  '識识 護护 譽誉 譯译 訳译 姦奸 俠侠 侶侣 偵侦 偽伪 僞伪 傑杰 傘伞 備备 傢家 傭佣 傷伤 傾倾 僅仅 僑侨',
  '價价 儀仪 億亿 優优 償偿 儲储 兒儿 黨党 兩两 冊册 軍军 農农 決决 況况 凍冻 淨净 準准 涼凉 減减 湊凑',
  '凜凛 幾几 鳳凤 憑凭 凱凯 擊击 劃划 劉刘 則则 剛刚 創创 刪删 別别 劑剂 劇剧 勵励 勁劲 動动 務务 勛勋',
  '勝胜 勞劳 勢势 勸劝 區区 醫医 協协 單单 卻却 廠厂 廳厅 歷历 厲厉 壓压 厭厌 廁厕 廚厨 廈厦 參参 葉叶',
  '嘆叹 孫孙 寶宝 審审 寬宽 寵宠 對对 尋寻 導导 壽寿 將将 專专 爾尔 塵尘 監监 盡尽 層层 屬属 岡冈 峽峡',
  '嶺岭 嶽岳 帶带 幫帮 幣币 幹干 廢废 異异 棄弃 張张 強强 彈弹 彎弯 歸归 當当 錄录 徹彻 徵征 徑径 從从',
  '復复 後后 憶忆 憂忧 懷怀 態态 懇恳 惱恼 悅悦 悶闷 驚惊 懼惧 慘惨 懲惩 慣惯 慶庆 慾欲 憲宪 憊惫 應应',
  '懶懒 懸悬 戲戏 戶户 執执 擴扩 揚扬 擾扰 撫抚 拋抛 搶抢 報报 擔担 擬拟 擁拥 攔拦 擰拧 撥拨 擇择 掛挂',
  '摯挚 攣挛 擠挤 揮挥 挾挟 損损 撿检 換换 搗捣 據据 捲卷 掙挣 採采 揀拣 搖摇 攜携 攝摄 擺摆 攤摊 撐撑',
  '撲扑 擋挡 權权 殺杀 雜杂 條条 來来 楊杨 極极 構构 槍枪 標标 樹树 橋桥 橫横 檔档 檢检 欄栏 歐欧 歡欢',
  '歲岁 殘残 毀毁 殼壳 漢汉 沒没 澤泽 潔洁 濟济 濱浜 濤涛 濫滥 濾滤 瀟潇 瀧泷 灣湾 災灾 煉炼 煩烦 熱热',
  '燒烧 燈灯 營营 燦灿 燭烛 爺爷 牆墙 獨独 獵猎 獻献 獸兽 現现 瑪玛 環环 療疗 皚皑 盜盗 盤盘 盧卢 眾众',
  '睜睁 瞞瞒 矚瞩 矯矫 礦矿 碼码 磚砖 礎础 禮礼 禍祸 禪禅 離离 種种 稱称 穩稳 窮穷 竊窃 競竞 筆笔 築筑',
  '簡简 籌筹 簽签 籃篮 類类 糧粮 紗纱 縱纵 紳绅 絆绊 紹绍 絞绞 絨绒 綁绑 緝缉 緩缓 緬缅 緯纬 緣缘 縛缚',
  '縫缝 縮缩 繃绷 繆缪 繳缴 繩绳 繭茧 羅罗 罰罚 罷罢 羈羁 義义 習习 翹翘 聞闻 聰聪 肅肃 腸肠 腎肾 腫肿',
  '膽胆 脈脉 腳脚 臘腊 臥卧 興兴 艷艳 蒼苍 蘋苹 蘆芦 虧亏 蝕蚀 蠻蛮 衝冲 誰谁 課课 諒谅 誼谊 諜谍 謊谎',
  '諧谐 謂谓 諺谚 謠谣 謙谦 謹谨 謬谬 譚谭 譜谱 譴谴 讚赞 豐丰 豬猪 貓猫 貞贞 負负 貢贡 貧贫 販贩 貪贪',
  '貫贯 責责 貸贷 貼贴 貽贻 貿贸 賀贺 賄贿 賈贾 賊贼 賑赈 賒赊 賓宾 賜赐 賠赔 賤贱 賦赋 賬账 賭赌 賺赚',
  '賽赛 趙赵 趕赶 趨趋 躍跃 軀躯 軋轧 軌轨 軒轩 軟软 斬斩 軸轴 輕轻 載载 較较 輔辅 輛辆 輩辈 輝辉 輪轮',
  '輯辑 輸输 轄辖 轉转 轍辙 轟轰 辭辞 辦办 邊边 遼辽 達达 遷迁 過过 邁迈 運运 還还 這这 進进 遠远 違违',
  '連连 遲迟 適适 選选 遺遗 避避 邀邀 鄧邓 鄭郑 鄰邻 醬酱 釋释 針针 釘钉 釣钓 鈍钝 鈔钞 鐘钟 鋼钢 鑰钥',
  '欽钦 鈞钧 鉤钩 鈕钮 錢钱 錦锦 錫锡 錯错 鍋锅 鍵键 鎖锁 鎮镇 鏡镜 鐵铁 鑄铸 鑒鉴 長长 閃闪 閉闭 問问',
  '閒闲 鬧闹 閩闽 閣阁 閱阅 閹阉 閻阎 闆板 闊阔 闡阐 隊队 陽阳 陰阴 陣阵 階阶 際际 陸陆 陳陈 險险 隨随',
  '隱隐 隸隶 難难 雞鸡 霧雾 靈灵 靜静 響响 頁页 頂顶 頃顷 項项 順顺 須须 預预 頑顽 頓顿 頒颁 頌颂 領领',
  '頗颇 頸颈 頻频 顆颗 題题 額额 顏颜 願愿 顧顾 顯显 飄飘 飯饭 飲饮 飾饰 飽饱 飼饲 餅饼 養养 馳驰 驅驱',
  '駁驳 駐驻 駝驼 駕驾 罵骂 驕骄 駱骆 駭骇 驗验 駿骏 騙骗 騷骚 驟骤 髮发 鬱郁 魯鲁 鮮鲜 鯉鲤 鯨鲸 鳴鸣',
  '鴉鸦 鴨鸭 鴻鸿 鵝鹅 鶴鹤 鷹鹰 麗丽 麥麦 麵面 黃黄 齋斋 齡龄 龜龟 員员 売卖 姫姬 嬢娘 駅站 桜樱 剣剑',
].join(' ')

const TRAD_JP_TO_SIMP: Record<string, string> = {}
for (const pair of TRAD_JP_TO_SIMP_LIST.split(/\s+/)) {
  if (pair.length === 2 && pair[0] !== pair[1] && !TRAD_JP_TO_SIMP[pair[0]]) {
    TRAD_JP_TO_SIMP[pair[0]] = pair[1]
  }
}

/** 将文本中的常见繁体字与日文汉字折算为常用简体字（用于宽容中文检索）。 */
export function foldZhVariants(raw: string): string {
  const s = String(raw || '').normalize('NFKC')
  let out = ''
  for (let i = 0; i < s.length; i++) {
    const ch = s[i]
    out += TRAD_JP_TO_SIMP[ch] || ch
  }
  return out
}

// 基于 zh-Hans-CN 拼音序的 23 个标准声母边界字（不含 I/U/V）
const PINYIN_BOUNDS: ReadonlyArray<readonly [string, string]> = [
  ['a', '阿'],
  ['b', '芭'],
  ['c', '擦'],
  ['d', '搭'],
  ['e', '蛾'],
  ['f', '发'],
  ['g', '噶'],
  ['h', '哈'],
  ['j', '击'],
  ['k', '喀'],
  ['l', '垃'],
  ['m', '妈'],
  ['n', '拿'],
  ['o', '哦'],
  ['p', '啪'],
  ['q', '期'],
  ['r', '然'],
  ['s', '撒'],
  ['t', '塌'],
  ['w', '挖'],
  ['x', '昔'],
  ['y', '压'],
  ['z', '匝'],
]

let _zhCollator: Intl.Collator | null | undefined = undefined

function getPinyinCollator(): Intl.Collator | null {
  if (_zhCollator !== undefined) return _zhCollator
  try {
    const c = new Intl.Collator('zh-Hans-CN')
    // 自检当前 JS 运行时 ICU 是否真正支持中文拼音排序
    if (c.compare('阿', '芭') < 0 && c.compare('夏', '压') < 0 && c.compare('阿', '夏') < 0) {
      _zhCollator = c
      return c
    }
  } catch {
    // ignore environments without ICU zh-Hans-CN
  }
  _zhCollator = null
  return null
}

const _initialCache = new Map<string, string>()

function charToPinyinInitial(ch: string, collator: Intl.Collator): string {
  const cached = _initialCache.get(ch)
  if (cached !== undefined) return cached
  let lo = 0
  let hi = PINYIN_BOUNDS.length - 1
  let res = ''
  if (collator.compare(ch, PINYIN_BOUNDS[0][1]) >= 0) {
    while (lo <= hi) {
      const mid = (lo + hi) >> 1
      if (collator.compare(ch, PINYIN_BOUNDS[mid][1]) >= 0) {
        res = PINYIN_BOUNDS[mid][0]
        lo = mid + 1
      } else {
        hi = mid - 1
      }
    }
  }
  if (_initialCache.size < 4096) _initialCache.set(ch, res)
  return res
}

/**
 * 提取一段文本的拼音首字母串（仅对中文/折算后简体汉字转首字母，保留 ASCII 字母数字）。
 * 示例："夏日狂想曲" -> "xrkxq"；"時姦勇者" -> "sjyz"；"清掃員伝説EX" -> "qsycsex"
 */
export function toPinyinInitials(raw: string): string {
  const collator = getPinyinCollator()
  if (!collator) return ''
  const folded = foldZhVariants(raw).toLowerCase()
  let out = ''
  for (let i = 0; i < folded.length; i++) {
    const ch = folded[i]
    const code = ch.charCodeAt(0)
    if ((code >= 97 && code <= 122) || (code >= 48 && code <= 57)) {
      out += ch
    } else if (code >= 0x4e00 && code <= 0x9fff) {
      out += charToPinyinInitial(ch, collator)
    }
  }
  return out
}
