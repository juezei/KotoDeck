// NextTrans 非侵入式 RPG Maker MV/MZ 翻译插件（卸载时删除本文件并还原 plugins.js）
/*:
 * @plugindesc NextTrans 整句上下文翻译挂载器（零单词盲替）
 * @author NextTrans
 */
(function () {
    "use strict";
    var LIVE_URL = "__LIVE_URL__";
    var PROJECT_ID = "__PROJECT_ID__";
    var INSTALLATION = "__INSTALLATION__";
    var RUNTIME_TOKEN = "__RUNTIME_TOKEN__";
    var CAPTURE_MISSED = __CAPTURE_MISSED__;
    var dict = Object.create(null);
    var loaded = false;
    var livePending = [];
    var liveAsked = Object.create(null);
    var liveTimer = null;
    var liveBackoffUntil = 0;
    var RE_CJK = /[\u4e00-\u9fff]/;
    var RE_KANA = /[\u3040-\u30ff]/;
    var RE_NEED = /[A-Za-z]{2,}|[\u3040-\u30ff]/;

    function flushLive() {
        liveTimer = null;
        if (!LIVE_URL || !PROJECT_ID || !livePending.length) return;
        if (Date.now() < liveBackoffUntil) return;
        var batch = livePending.splice(0, 8);
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("POST", LIVE_URL.replace(/\/+$/, "") + "/api/runtime/translate", true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.timeout = 12000;
            xhr.onreadystatechange = function () {
                if (xhr.readyState !== 4) return;
                if (xhr.status === 200) {
                    try {
                        var res = JSON.parse(xhr.responseText || "{}");
                        var trs = res.translations || {};
                        Object.keys(trs).forEach(function (k) {
                            if (trs[k]) dict[k] = trs[k];
                        });
                    } catch (e) {}
                } else {
                    liveBackoffUntil = Date.now() + 15000;
                }
                if (livePending.length && Date.now() >= liveBackoffUntil) {
                    liveTimer = setTimeout(flushLive, 350);
                }
            };
            xhr.onerror = xhr.ontimeout = function () {
                liveBackoffUntil = Date.now() + 15000;
            };
            xhr.send(JSON.stringify({ project_id: PROJECT_ID, installation: INSTALLATION, source: "rpgmaker",
                runtime_token: RUNTIME_TOKEN, capture_missed: CAPTURE_MISSED, texts: batch }));
        } catch (e) {
            liveBackoffUntil = Date.now() + 15000;
        }
    }

    function queueLive(text) {
        if (!LIVE_URL || !PROJECT_ID || Date.now() < liveBackoffUntil) return;
        if (!text || text.length < 2 || text.length > 360) return;
        if (!RE_NEED.test(text) || (RE_CJK.test(text) && !RE_KANA.test(text))) return;
        if (liveAsked[text] || livePending.length >= 80) return;
        liveAsked[text] = 1;
        livePending.push(text);
        if (!liveTimer) liveTimer = setTimeout(flushLive, 300);
    }
    function loadDict() {
        if (loaded) return;
        loaded = true;
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "data/nexttrans_dict.json", false);
            xhr.overrideMimeType("application/json");
            xhr.send(null);
            if (xhr.status === 200 || xhr.status === 0) {
                Object.assign(dict, JSON.parse(xhr.responseText || "{}"));
            }
        } catch (e) {
            console.warn("[NextTrans] failed to load dict:", e);
        }
    }

    var ntEnabled = true;
    if (typeof window !== "undefined" && window.addEventListener) {
        window.addEventListener("keydown", function (ev) {
            if (ev && (ev.key === "F8" || ev.keyCode === 119)) {
                ntEnabled = !ntEnabled;
                try { console.info("[NextTrans] " + (ntEnabled ? "已恢复中文显示" : "已切换为原文显示")); } catch (e) {}
            }
        });
    }

    function tr(text) {
        if (!ntEnabled || !text || typeof text !== "string") return text;
        if (Object.prototype.hasOwnProperty.call(dict, text)) return dict[text];
        if (text.indexOf("\n") >= 0) {
            var parts = text.split("\n"), out = [], changed = false;
            for (var i = 0; i < parts.length; i++) {
                if (Object.prototype.hasOwnProperty.call(dict, parts[i])) {
                    out.push(dict[parts[i]]); changed = true;
                } else {
                    out.push(parts[i]);
                }
            }
            if (changed) return out.join("\n");
        }
        queueLive(text);
        return text;
    }

    loadDict();

    // 按视觉宽度自动折行（忽略 \C[2] / \N[1] 等控制符宽度，避免对话框文字溢出）
    var RE_CTRL = /^(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}])/;
    function wrapText(text, maxUnits) {
        if (!text || !maxUnits || maxUnits < 8) return String(text || "").split("\n");
        var out = [];
        var paragraphs = String(text).split("\n");
        for (var p = 0; p < paragraphs.length; p++) {
            var line = paragraphs[p];
            if (!line) { out.push(""); continue; }
            var cur = "", width = 0, i = 0;
            while (i < line.length) {
                var rest = line.slice(i);
                var m = RE_CTRL.exec(rest);
                if (m) {
                    cur += m[1];
                    i += m[1].length;
                    continue;
                }
                var ch = line[i];
                var cw = ch.charCodeAt(0) <= 0x7f ? 0.55 : 1.0;
                if (width + cw > maxUnits && cur) {
                    out.push(cur);
                    cur = ch;
                    width = cw;
                } else {
                    cur += ch;
                    width += cw;
                }
                i++;
            }
            if (cur) out.push(cur);
        }
        return out;
    }

    // 1. 拦截事件对话（在 command101 层把连续 401 合并为整段查表 + 自动折行，兼容 MV & MZ 及消息插件）
    var _ntActiveBlock = null;
    var _add = Game_Message.prototype.add;
    Game_Message.prototype.add = function (text) {
        if (_ntActiveBlock) {
            if (!_ntActiveBlock.flushed) {
                _ntActiveBlock.flushed = true;
                var outLines = _ntActiveBlock.lines;
                for (var i = 0; i < outLines.length; i++) {
                    _add.call(this, outLines[i]);
                }
            }
            return;
        }
        return _add.call(this, tr(text));
    };

    if (typeof Game_Interpreter !== "undefined" && Game_Interpreter.prototype.command101) {
        var _cmd101 = Game_Interpreter.prototype.command101;
        Game_Interpreter.prototype.command101 = function () {
            if (!$gameMessage.isBusy() && this._list) {
                var rawLines = [];
                var idx = this._index + 1;
                while (idx < this._list.length && this._list[idx] && this._list[idx].code === 401) {
                    var p0 = this._list[idx].parameters && this._list[idx].parameters[0];
                    if (typeof p0 === "string") rawLines.push(p0);
                    idx++;
                }
                if (rawLines.length > 0) {
                    var joined = rawLines.join("\n");
                    if (Object.prototype.hasOwnProperty.call(dict, joined)) {
                        var cmdParams = (arguments.length && Array.isArray(arguments[0])) ? arguments[0] : (this._params || []);
                        var hasFace = !!(cmdParams && cmdParams[0]);
                        var wrapped = wrapText(dict[joined], hasFace ? 22 : 28);
                        _ntActiveBlock = { lines: wrapped, flushed: false };
                        try {
                            return _cmd101.apply(this, arguments);
                        } finally {
                            _ntActiveBlock = null;
                        }
                    } else if (rawLines.length > 1) {
                        queueLive(joined);
                    }
                }
            }
            return _cmd101.apply(this, arguments);
        };
    }
    var _setChoices = Game_Message.prototype.setChoices;
    Game_Message.prototype.setChoices = function (choices, defaultType, cancelType) {
        var mapped = choices ? choices.map(tr) : choices;
        return _setChoices.call(this, mapped, defaultType, cancelType);
    };

    // 2. 拦截菜单/界面绘制文本（O(1) 精确查表）与中文字体回退（防 MV/MZ 方块字）
    var CJK_FONT_FALLBACK = '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif';
    if (Window_Base.prototype.standardFontFace) {
        var _stdFont = Window_Base.prototype.standardFontFace;
        Window_Base.prototype.standardFontFace = function () {
            var base = _stdFont.call(this) || "GameFont";
            return base.indexOf("Microsoft YaHei") >= 0 ? base : (base + ", " + CJK_FONT_FALLBACK);
        };
    }
    if (Window_Base.prototype.resetFontSettings) {
        var _resetFont = Window_Base.prototype.resetFontSettings;
        Window_Base.prototype.resetFontSettings = function () {
            _resetFont.call(this);
            if (this.contents && typeof this.contents.fontFace === "string" && this.contents.fontFace.indexOf("Microsoft YaHei") < 0) {
                this.contents.fontFace = this.contents.fontFace + ", " + CJK_FONT_FALLBACK;
            }
        };
    }
    var _drawText = Window_Base.prototype.drawText;
    Window_Base.prototype.drawText = function (text, x, y, maxWidth, align) {
        return _drawText.call(this, typeof text === "string" ? tr(text) : text, x, y, maxWidth, align);
    };

    // 3. 拦截数据库（角色/道具/技能/系统词条）
    var _onLoad = DataManager.onLoad;
    DataManager.onLoad = function (object) {
        _onLoad.call(this, object);
        if (!object) return;
        if (Array.isArray(object)) {
            for (var i = 0; i < object.length; i++) {
                var it = object[i];
                if (!it || typeof it !== "object") continue;
                ["name", "nickname", "profile", "description", "message1", "message2", "message3", "message4"].forEach(function (k) {
                    if (typeof it[k] === "string" && it[k]) it[k] = tr(it[k]);
                });
            }
        } else if (object === $dataSystem) {
            if (object.gameTitle) object.gameTitle = tr(object.gameTitle);
            if (object.terms) {
                ["basic", "commands", "params"].forEach(function (sec) {
                    if (Array.isArray(object.terms[sec])) {
                        object.terms[sec] = object.terms[sec].map(function (s) { return typeof s === "string" ? tr(s) : s; });
                    }
                });
                if (object.terms.messages) {
                    Object.keys(object.terms.messages).forEach(function (k) {
                        var v = object.terms.messages[k];
                        if (typeof v === "string") object.terms.messages[k] = tr(v);
                    });
                }
            }
        }
    };
})();
