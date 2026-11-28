// NextTrans 非侵入式 RPG Maker MV/MZ 翻译插件（卸载时删除本文件并还原 plugins.js）
/*:
 * @plugindesc NextTrans 整句上下文翻译挂载器（零单词盲替）
 * @author NextTrans
 */
(function () {
    "use strict";
    var dict = {};
    var loaded = false;

    function loadDict() {
        if (loaded) return;
        loaded = true;
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "data/nexttrans_dict.json", false);
            xhr.overrideMimeType("application/json");
            xhr.send(null);
            if (xhr.status === 200 || xhr.status === 0) {
                dict = JSON.parse(xhr.responseText || "{}");
            }
        } catch (e) {
            console.warn("[NextTrans] failed to load dict:", e);
        }
    }

    function tr(text) {
        if (!text || typeof text !== "string") return text;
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
        return text;
    }

    loadDict();

    // 1. 拦截事件对话与选项（在 \N[1] / \V[1] 等控制符展开前整句替换）
    var _add = Game_Message.prototype.add;
    Game_Message.prototype.add = function (text) {
        return _add.call(this, tr(text));
    };

    var _setChoices = Game_Message.prototype.setChoices;
    Game_Message.prototype.setChoices = function (choices, defaultType, cancelType) {
        var mapped = choices ? choices.map(tr) : choices;
        return _setChoices.call(this, mapped, defaultType, cancelType);
    };

    // 2. 拦截菜单/界面绘制文本（O(1) 精确查表）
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
